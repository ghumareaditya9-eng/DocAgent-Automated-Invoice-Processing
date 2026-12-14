from contextlib import asynccontextmanager
import uuid
import logging
from datetime import datetime, timezone
from fastapi import FastAPI, UploadFile, File, HTTPException, Depends, Query, BackgroundTasks
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional, List, Dict, Any
from sqlalchemy.orm import Session

from agent.graph import build_workflow
from tools.pdf_parser import pdf_to_text
from tools.duplicate_checker import check_file_hash_gate
from db.session import init_db, get_db, SessionLocal
from db.repository import (
    save_processed_invoice,
    get_invoice_by_id,
    get_invoice_by_thread_id,
    list_invoices,
    get_pending_reviews,
    record_human_decision,
    get_analytics_summary,
)

logger = logging.getLogger(__name__)

# In-Memory Background Job Execution Registry
JOBS_STORE: Dict[str, Dict[str, Any]] = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialize database tables on startup
    init_db()
    yield


app = FastAPI(
    title="DocAgent — Agentic Invoice Processing Engine",
    description="Agentic document workflow engine with multi-modal LLM extraction, compliance rules, statistical anomaly detection, and human review.",
    version="1.0.0",
    lifespan=lifespan,
)

# Allow CORS for UI interaction
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

agent = build_workflow()


@app.get("/health")
def health_check():
    """Health check endpoint."""
    return {"status": "healthy", "service": "doc-agent-api", "version": "1.0.0"}


def _execute_agent_pipeline(content: bytes, filename: str, mime_type: str) -> Dict[str, Any]:
    """Helper executing the complete LangGraph invoice agent workflow."""
    text = ""
    if filename.lower().endswith(".pdf"):
        try:
            text = pdf_to_text(content)
        except Exception:
            pass
    else:
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError:
            pass

    config = {"configurable": {"thread_id": filename}}
    result = agent.invoke({
        "document_text": text,
        "document_bytes": content,
        "mime_type": mime_type,
        "document_path": filename,
        "file_hash": None,
        "is_hash_blocked": False,
        "supersedes_id": None,
        "tampering_detected": False,
        "tampering_reasons": [],
        "text_quality_score": 1.0,
        "extracted_data": None,
        "reader_b_data": None,
        "reader_disagreements": [],
        "verification_level": "none",
        "extraction_confidence": 0.0,
        "validation_results": [],
        "anomalies": [],
        "is_duplicate": False,
        "is_near_duplicate": False,
        "risk_score": 0.0,
        "decision": "pending",
        "decision_reasoning": "",
        "approval_level": "auto",
        "human_verified": False,
        "reentry_count": 0,
        "extraction_retries": 0,
        "extraction_error": None,
        "audit_trail": [],
        "messages": [],
    }, config=config)

    state_snapshot = agent.get_state(config)
    is_paused = len(state_snapshot.tasks) > 0 and any(task.interrupts for task in state_snapshot.tasks)
    status = "pending_review" if is_paused else "completed"

    response_data = {
        "status": status,
        "thread_id": filename,
        "filename": filename,
        "extracted_data": result.get("extracted_data"),
        "invoice": result.get("extracted_data"),
        "decision": result.get("decision", "flag_review" if is_paused else "unknown"),
        "approval_level": result.get("approval_level", "unknown"),
        "risk_score": result.get("risk_score", 0.0),
        "decision_reasoning": result.get("decision_reasoning", ""),
        "reasoning": result.get("decision_reasoning", ""),
        "verification_level": result.get("verification_level", "none"),
        "file_hash": result.get("file_hash"),
        "anomalies": result.get("anomalies", []),
        "validation_results": result.get("validation_results", []),
        "audit_trail": result.get("audit_trail", []),
        "is_duplicate": result.get("is_duplicate", False),
        "is_near_duplicate": result.get("is_near_duplicate", False),
        "reason_codes": result.get("reason_codes", []),
        "escalation_triggered": result.get("escalation_triggered", False),
    }
    return response_data


def run_invoice_background_job(job_id: str, content: bytes, filename: str, mime_type: str) -> None:
    """Background worker task executed via FastAPI BackgroundTasks."""
    try:
        response_data = _execute_agent_pipeline(content, filename, mime_type)
        with SessionLocal() as db:
            try:
                saved_record = save_processed_invoice(db, response_data, thread_id=filename, filename=filename)
                response_data["db_id"] = saved_record.id
            except Exception as exc:
                response_data["db_warning"] = str(exc)

        JOBS_STORE[job_id]["status"] = "completed"
        JOBS_STORE[job_id]["completed_at"] = datetime.now(timezone.utc).isoformat()
        JOBS_STORE[job_id]["result"] = response_data
    except Exception as exc:
        logger.error(f"Background processing job {job_id} failed: {exc}", exc_info=True)
        JOBS_STORE[job_id]["status"] = "failed"
        JOBS_STORE[job_id]["completed_at"] = datetime.now(timezone.utc).isoformat()
        JOBS_STORE[job_id]["error"] = str(exc)


@app.post("/process")
async def process_invoice(
    file: UploadFile = File(...),
    async_mode: bool = Query(False, description="If True, returns 202 Accepted with a job_id for non-blocking processing"),
    background_tasks: BackgroundTasks = None,
    db: Session = Depends(get_db),
):
    """
    Process an uploaded invoice file (PDF/Image/Text).
    Supports synchronous and asynchronous (202 Accepted) modes with sub-2ms pre-LLM hash gating.
    """
    if not file.filename:
        raise HTTPException(status_code=400, detail="No file uploaded.")

    content = await file.read()
    mime_type = file.content_type or "application/octet-stream"

    # Fast <2ms Pre-LLM Hash Gate check
    gate_result = check_file_hash_gate(content)
    file_hash = gate_result.get("file_hash", "")

    # Non-blocking Async Mode (202 Accepted)
    if async_mode:
        if gate_result.get("is_blocked"):
            return JSONResponse(
                status_code=409,
                content={
                    "status": "rejected",
                    "file_hash": file_hash,
                    "decision": "reject",
                    "reason": gate_result.get("reason", "Duplicate file upload blocked."),
                    "reason_codes": ["EXACT_FILE_HASH_DUPLICATE"],
                    "message": "Instant reject ($0 LLM Cost) via Pre-LLM SQL Hash Gate.",
                }
            )

        job_id = f"job_{uuid.uuid4().hex[:12]}"
        JOBS_STORE[job_id] = {
            "job_id": job_id,
            "status": "processing",
            "filename": file.filename,
            "file_hash": file_hash,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "completed_at": None,
            "result": None,
            "error": None,
        }

        if background_tasks:
            background_tasks.add_task(run_invoice_background_job, job_id, content, file.filename, mime_type)
        else:
            # Fallback if background_tasks dependency wasn't directly passed
            import asyncio
            asyncio.create_task(asyncio.to_thread(run_invoice_background_job, job_id, content, file.filename, mime_type))

        return JSONResponse(
            status_code=202,
            content={
                "job_id": job_id,
                "status": "processing",
                "filename": file.filename,
                "file_hash": file_hash,
                "message": "Invoice accepted and enqueued for non-blocking processing.",
                "check_status_url": f"/jobs/{job_id}",
            }
        )

    # Synchronous processing mode
    try:
        response_data = _execute_agent_pipeline(content, file.filename, mime_type)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Agent workflow failed: {str(e)}")

    # Persist to database
    try:
        saved_record = save_processed_invoice(db, response_data, thread_id=file.filename, filename=file.filename)
        response_data["db_id"] = saved_record.id
    except Exception as exc:
        response_data["db_warning"] = str(exc)

    return response_data


@app.post("/process/async", status_code=202)
async def process_invoice_async(
    file: UploadFile = File(...),
    background_tasks: BackgroundTasks = None,
    db: Session = Depends(get_db),
):
    """Convenience dedicated endpoint for non-blocking asynchronous processing (202 Accepted)."""
    return await process_invoice(file=file, async_mode=True, background_tasks=background_tasks, db=db)


@app.get("/jobs/{job_id}")
def get_job_status(job_id: str):
    """Poll asynchronous job processing status and retrieve completed invoice results."""
    job = JOBS_STORE.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found.")
    return job


@app.get("/jobs")
def list_jobs(limit: int = Query(20, ge=1, le=100)):
    """List recent background processing jobs."""
    jobs_list = sorted(JOBS_STORE.values(), key=lambda j: j.get("created_at", ""), reverse=True)
    return {
        "total": len(jobs_list),
        "jobs": [
            {
                "job_id": j["job_id"],
                "status": j["status"],
                "filename": j.get("filename"),
                "file_hash": j.get("file_hash"),
                "created_at": j.get("created_at"),
                "completed_at": j.get("completed_at"),
            }
            for j in jobs_list[:limit]
        ],
    }


class ResumeRequest(BaseModel):
    action: str  # "approve" or "reject"
    reasoning: str = ""
    reviewer_name: str = "Manager"


@app.post("/resume/{thread_id}")
def resume_invoice(
    thread_id: str,
    payload: ResumeRequest,
    db: Session = Depends(get_db),
):
    """
    Resume an interrupted LangGraph invoice workflow with human approval/rejection.
    """
    from langgraph.types import Command
    
    config = {"configurable": {"thread_id": thread_id}}
    state_snapshot = agent.get_state(config)
    
    is_paused = len(state_snapshot.tasks) > 0 and any(task.interrupts for task in state_snapshot.tasks)
    if not is_paused:
        raise HTTPException(status_code=400, detail="Graph is not currently paused.")
    
    # Send the human decision back to the interrupted node
    human_input = {
        "decision": "auto_approve" if payload.action == "approve" else "reject",
        "reasoning": payload.reasoning or f"Human explicitly {payload.action}d by {payload.reviewer_name}.",
    }
    
    try:
        result = agent.invoke(Command(resume=human_input), config=config)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to resume agent: {str(e)}")
        
    # Update DB record with human decision
    record_human_decision(
        db=db,
        thread_id=thread_id,
        human_action=payload.action,
        reasoning=payload.reasoning,
        reviewer_name=payload.reviewer_name,
    )

    return {
        "status": "completed",
        "thread_id": thread_id,
        "invoice": result.get("extracted_data"),
        "decision": result.get("decision", "unknown"),
        "approval_level": result.get("approval_level", "unknown"),
        "risk_score": result.get("risk_score", 0.0),
        "reasoning": result.get("decision_reasoning", ""),
        "anomalies": result.get("anomalies", []),
        "validation_results": result.get("validation_results", []),
        "audit_trail": result.get("audit_trail", []),
    }


@app.get("/invoices")
def get_invoices(
    status: Optional[str] = Query(None, description="Filter by status (completed, pending_review, etc.)"),
    decision: Optional[str] = Query(None, description="Filter by decision (auto_approve, flag_review, reject)"),
    vendor: Optional[str] = Query(None, description="Filter by vendor name substring"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    """List processed invoices with pagination and filtering."""
    items, total = list_invoices(db, status=status, decision=decision, vendor_name=vendor, limit=limit, offset=offset)
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [
            {
                "id": inv.id,
                "thread_id": inv.thread_id,
                "filename": inv.filename,
                "vendor_name": inv.vendor_name,
                "invoice_number": inv.invoice_number,
                "invoice_date": inv.invoice_date,
                "total_amount": inv.total_amount,
                "currency": inv.currency,
                "decision": inv.decision,
                "approval_level": inv.approval_level,
                "risk_score": inv.risk_score,
                "status": inv.status,
                "created_at": inv.created_at.isoformat() if inv.created_at else None,
            }
            for inv in items
        ],
    }


@app.get("/invoices/{invoice_id}")
def get_invoice_detail(invoice_id: str, db: Session = Depends(get_db)):
    """Retrieve complete invoice details including line items, validations, anomalies, and audit log."""
    inv = get_invoice_by_id(db, invoice_id)
    if not inv:
        # Fallback to check by thread_id
        inv = get_invoice_by_thread_id(db, invoice_id)
    if not inv:
        raise HTTPException(status_code=404, detail=f"Invoice '{invoice_id}' not found.")

    return {
        "id": inv.id,
        "thread_id": inv.thread_id,
        "filename": inv.filename,
        "vendor_name": inv.vendor_name,
        "vendor_id": inv.vendor_id,
        "invoice_number": inv.invoice_number,
        "invoice_date": inv.invoice_date,
        "due_date": inv.due_date,
        "currency": inv.currency,
        "subtotal": inv.subtotal,
        "tax_amount": inv.tax_amount,
        "total_amount": inv.total_amount,
        "payment_terms": inv.payment_terms,
        "confidence_score": inv.confidence_score,
        "visual_amount": inv.visual_amount,
        "visual_discrepancy_detected": inv.visual_discrepancy_detected,
        "visual_notes": inv.visual_notes,
        "is_duplicate": inv.is_duplicate,
        "risk_score": inv.risk_score,
        "decision": inv.decision,
        "approval_level": inv.approval_level,
        "decision_reasoning": inv.decision_reasoning,
        "status": inv.status,
        "reviewed_by": inv.reviewed_by,
        "reviewed_at": inv.reviewed_at.isoformat() if inv.reviewed_at else None,
        "review_notes": inv.review_notes,
        "created_at": inv.created_at.isoformat() if inv.created_at else None,
        "line_items": [
            {
                "description": item.description,
                "quantity": item.quantity,
                "unit_price": item.unit_price,
                "total": item.total,
            }
            for item in inv.line_items
        ],
        "validations": [
            {
                "rule_name": v.rule_name,
                "passed": v.passed,
                "severity": v.severity,
                "message": v.message,
                "field": v.field,
            }
            for v in inv.validations
        ],
        "anomalies": [
            {
                "type": a.type,
                "severity": a.severity,
                "score": a.score,
                "message": a.message,
            }
            for a in inv.anomalies
        ],
        "audit_trail": [
            {
                "step": aud.step,
                "timestamp": aud.timestamp,
                "detail": aud.detail,
            }
            for aud in inv.audit_trail
        ],
    }


@app.get("/reviews/pending")
def list_pending_human_reviews(db: Session = Depends(get_db)):
    """List all invoices currently requiring manager or director review."""
    pending = get_pending_reviews(db)
    return {
        "pending_count": len(pending),
        "invoices": [
            {
                "id": inv.id,
                "thread_id": inv.thread_id,
                "vendor_name": inv.vendor_name,
                "invoice_number": inv.invoice_number,
                "total_amount": inv.total_amount,
                "currency": inv.currency,
                "approval_level": inv.approval_level,
                "risk_score": inv.risk_score,
                "reasoning": inv.decision_reasoning,
                "created_at": inv.created_at.isoformat() if inv.created_at else None,
                "failed_rules_count": sum(1 for v in inv.validations if not v.passed),
                "anomalies_count": len(inv.anomalies),
            }
            for inv in pending
        ],
    }


@app.get("/analytics")
def get_analytics(db: Session = Depends(get_db)):
    """Executive spend and accuracy analytics dashboard."""
    return get_analytics_summary(db)
