"""
DocAgent Deterministic 2-Pillar Scoring & Routing Engine
========================================================
Combines:
  - Pillar 1: Extraction & Observer Trust (Max 0.50)
  - Pillar 2: Hard Math & SQL Deduplication (Max 0.50)
Produces bounded composite risk score in [0.00, 1.00] and deterministic routing:
  - Deterministic Disqualifier (Exact SQL Duplicate, Corrupted) -> AUTO_REJECT
  - 0.20 <= R or LLM Discrepancy or Tampering                   -> HUMAN_REVIEW (Director / Manager)
  - R < 0.20 & Clean Math                                      -> AUTO_APPROVE
"""

import re
from enum import Enum
from difflib import SequenceMatcher
from typing import Dict, Any, List, Tuple, Optional


class ReasonCode(str, Enum):
    """Explicit, machine-readable reason codes for compliance and routing decisions."""
    # Deterministic Hard Disqualifiers -> AUTO_REJECT
    HARD_DUPLICATE_INVOICE = "HARD_DUPLICATE_INVOICE"
    EXACT_FILE_HASH_DUPLICATE = "EXACT_FILE_HASH_DUPLICATE"
    CORRUPTED_DOCUMENT = "CORRUPTED_DOCUMENT"

    # Extraction & Observer Trust -> HUMAN_REVIEW (Escalated/High Risk)
    VISUAL_TEXT_MISMATCH = "VISUAL_TEXT_MISMATCH"
    OBSERVER_TOTAL_DIFF = "OBSERVER_TOTAL_DIFF"
    LOW_VENDOR_SIMILARITY = "LOW_VENDOR_SIMILARITY"
    INVOICE_NUMBER_DISCREPANCY = "INVOICE_NUMBER_DISCREPANCY"
    UNVERIFIED_EVIDENCE_SNIPPETS = "UNVERIFIED_EVIDENCE_SNIPPETS"

    # Math & Compliance -> Score Penalties / HUMAN_REVIEW
    MATH_LINE_ITEM_MISMATCH = "MATH_LINE_ITEM_MISMATCH"
    MISSING_LINE_ITEMS = "MISSING_LINE_ITEMS"
    MATH_TAX_MISMATCH = "MATH_TAX_MISMATCH"
    INVALID_DATE_SEQUENCE = "INVALID_DATE_SEQUENCE"
    EXCEEDS_PAYOUT_CAP = "EXCEEDS_PAYOUT_CAP"


class EvaluationResult(tuple):
    """Tuple subclass preserving (score, breaker, reasons) backward compatibility while exposing reason_codes."""

    def __new__(cls, score: float, breaker: bool, reasons: List[str], reason_codes: Optional[List[str]] = None):
        return super().__new__(cls, (score, breaker, reasons))

    def __init__(self, score: float, breaker: bool, reasons: List[str], reason_codes: Optional[List[str]] = None):
        self.score = score
        self.breaker = breaker
        self.reasons = reasons
        self.reason_codes = reason_codes or []


def normalize_str(s: str) -> str:
    """Lowercases and strips non-alphanumeric chars for clean comparison."""
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def normalize_whitespace(s: str) -> str:
    """Collapses multiple spaces/newlines into single spaces for snippet matching."""
    return re.sub(r"\s+", " ", (s or "").strip()).lower()


def evaluate_pillar_1_trust(
    obs_a: Dict[str, Any], 
    obs_b: Optional[Dict[str, Any]], 
    verifier_text: str
) -> EvaluationResult:
    """
    Pillar 1: Cross-examines Observer A (Gemini) and Observer B (GPT-4o-mini).
    Returns: EvaluationResult(p1_score [max 0.50], escalation_breaker_triggered, list_of_reasons, reason_codes)
    """
    score = 0.0
    reasons: List[str] = []
    reason_codes: List[str] = []
    escalation_breaker = False

    obs_a = obs_a or {}
    obs_b = obs_b or {}

    # 1. ESCALATION BREAKER: Visual Tampering flagged by Observer A
    if obs_a.get("visual_discrepancy_detected") is True:
        escalation_breaker = True
        score += 0.50
        reasons.append("CRITICAL: Visual vs. Digital layer tampering detected by Observer A.")
        reason_codes.append(ReasonCode.VISUAL_TEXT_MISMATCH.value)

    # 2. ESCALATION BREAKER: Total Amount Mismatch (> $0.05)
    total_a = float(obs_a.get("total_amount") or 0.0)
    total_b = float(obs_b.get("total_amount") or -999.0)
    if abs(total_a - total_b) > 0.05:
        escalation_breaker = True
        score += 0.30
        reasons.append(f"CRITICAL: Observer total mismatch (A: {total_a:.2f} vs B: {total_b:.2f}).")
        reason_codes.append(ReasonCode.OBSERVER_TOTAL_DIFF.value)

    # 3. SOFT CHECK: Vendor Name Similarity (< 80% -> +0.20)
    vendor_a = normalize_str(obs_a.get("vendor_name", ""))
    vendor_b = normalize_str(obs_b.get("vendor_name", ""))
    similarity = SequenceMatcher(None, vendor_a, vendor_b).ratio()
    if similarity < 0.80:
        score += 0.20
        reasons.append(f"P1 (+0.20): Vendor name low similarity ({similarity:.0%}).")
        reason_codes.append(ReasonCode.LOW_VENDOR_SIMILARITY.value)

    # 4. SOFT CHECK: Invoice Number Match (Normalized mismatch -> +0.15)
    inv_a = normalize_str(obs_a.get("invoice_number", ""))
    inv_b = normalize_str(obs_b.get("invoice_number", ""))
    if inv_a != inv_b:
        score += 0.15
        reasons.append(f"P1 (+0.15): Invoice number discrepancy ('{inv_a}' vs '{inv_b}').")
        reason_codes.append(ReasonCode.INVOICE_NUMBER_DISCREPANCY.value)

    # 5. SOFT CHECK: Evidence Snippet Grounding (+0.15 if any snippet is unverified)
    norm_source_text = normalize_whitespace(verifier_text)
    snippets = obs_b.get("evidence_snippets") or {}
    missing_snippets = []
    for field, quote in snippets.items():
        if not quote or normalize_whitespace(quote) not in norm_source_text:
            missing_snippets.append(field)

    if missing_snippets or not snippets:
        score += 0.15
        reasons.append(f"P1 (+0.15): Unverified grounding snippets for {missing_snippets or ['all']}.")
        reason_codes.append(ReasonCode.UNVERIFIED_EVIDENCE_SNIPPETS.value)

    return EvaluationResult(min(round(score, 2), 0.50), escalation_breaker, reasons, reason_codes)


def evaluate_pillar_2_math(
    obs_a: Dict[str, Any], 
    is_sql_duplicate: bool,
    payout_cap: float = 10000.0
) -> EvaluationResult:
    """
    Pillar 2: Validates internal invoice arithmetic, SQL deduplication, dates, and caps.
    Returns: EvaluationResult(p2_score [max 0.50], hard_breaker_triggered, list_of_reasons, reason_codes)
    """
    score = 0.0
    reasons: List[str] = []
    reason_codes: List[str] = []
    hard_breaker = False

    obs_a = obs_a or {}

    # 1. HARD BREAKER: Semantic Duplicate in SQL DB (Same Vendor + Invoice #)
    if is_sql_duplicate:
        hard_breaker = True
        reasons.append("CRITICAL: Duplicate Invoice # for this vendor already exists in SQL DB.")
        reason_codes.append(ReasonCode.HARD_DUPLICATE_INVOICE.value)

    # 2. MATH CHECK A: Sum of Line Items == Subtotal (+0.25)
    line_items = obs_a.get("line_items") or []
    subtotal = float(obs_a.get("subtotal") or 0.0)
    tax = float(obs_a.get("tax_amount") or 0.0)
    total = float(obs_a.get("total_amount") or 0.0)

    if line_items:
        calculated_subtotal = sum(
            float(item.get("quantity", 1)) * float(item.get("unit_price", 0.0))
            for item in line_items
        )
        if abs(calculated_subtotal - subtotal) > 0.05:
            score += 0.25
            reasons.append(
                f"P2 (+0.25): Line-item sum ({calculated_subtotal:.2f}) != Subtotal ({subtotal:.2f})."
            )
            reason_codes.append(ReasonCode.MATH_LINE_ITEM_MISMATCH.value)
    else:
        score += 0.25
        reasons.append("P2 (+0.25): No line items extracted to verify math.")
        reason_codes.append(ReasonCode.MISSING_LINE_ITEMS.value)

    # 3. MATH CHECK B: Subtotal + Tax == Total (+0.25)
    if abs((subtotal + tax) - total) > 0.05:
        score += 0.25
        reasons.append(
            f"P2 (+0.25): Subtotal ({subtotal:.2f}) + Tax ({tax:.2f}) != Total ({total:.2f})."
        )
        reason_codes.append(ReasonCode.MATH_TAX_MISMATCH.value)

    # 4. COMPLIANCE CHECK A: Due Date >= Invoice Date (+0.15)
    inv_date = obs_a.get("invoice_date")  # Expected ISO format YYYY-MM-DD
    due_date = obs_a.get("due_date")
    if inv_date and due_date and str(due_date) < str(inv_date):
        score += 0.15
        reasons.append(f"P2 (+0.15): Due date ({due_date}) is earlier than invoice date ({inv_date}).")
        reason_codes.append(ReasonCode.INVALID_DATE_SEQUENCE.value)

    # 5. COMPLIANCE CHECK B: High-Value Payout Cap (+0.25 forces Human Review)
    currency = str(obs_a.get("currency") or "USD").upper()
    effective_cap = payout_cap * 10 if currency == "INR" else payout_cap
    if total > effective_cap:
        score += 0.25
        reasons.append(f"P2 (+0.25): Total ({total:.2f}) exceeds auto-approval cap ({effective_cap:.2f}).")
        reason_codes.append(ReasonCode.EXCEEDS_PAYOUT_CAP.value)

    return EvaluationResult(min(round(score, 2), 0.50), hard_breaker, reasons, reason_codes)


def run_decision_engine(
    obs_a: Dict[str, Any], 
    obs_b: Optional[Dict[str, Any]], 
    verifier_text: str, 
    is_sql_duplicate: bool,
    payout_cap: float = 10000.0,
    is_corrupted: bool = False,
) -> Dict[str, Any]:
    """
    Combines Pillar 1 & Pillar 2 into a final deterministic routing decision.
    
    Routing Principles:
      - AUTO_REJECT: Strictly reserved for provably deterministic disqualifiers
        (Exact SQL duplicate vendor+invoice#, corrupt/unreadable file, or hash gate block).
      - HUMAN_REVIEW: LLM disagreements, visual tampering alerts, payout cap breaches,
        and high risk score (R >= 0.20) are escalated to human review, preventing silent rejections.
      - AUTO_APPROVE: Clean math, verified observer agreement, and composite risk R < 0.20.
    """
    p1_res = evaluate_pillar_1_trust(obs_a, obs_b, verifier_text)
    p2_res = evaluate_pillar_2_math(obs_a, is_sql_duplicate, payout_cap=payout_cap)

    p1_score, p1_breaker, p1_reasons = p1_res[0], p1_res[1], p1_res[2]
    p1_codes = getattr(p1_res, "reason_codes", [])
    p2_score, p2_breaker, p2_reasons = p2_res[0], p2_res[1], p2_res[2]
    p2_codes = getattr(p2_res, "reason_codes", [])

    composite_score = round(p1_score + p2_score, 2)  # Naturally bounded in [0.00, 1.00]
    all_reasons = list(p1_reasons + p2_reasons)
    all_codes = list(p1_codes + p2_codes)

    if is_corrupted:
        all_reasons.append("CRITICAL: Unrecoverable document corruption or missing mandatory fields.")
        all_codes.append(ReasonCode.CORRUPTED_DOCUMENT.value)

    # 1. Deterministic Hard Disqualifiers -> AUTO_REJECT
    if p2_breaker or is_corrupted:
        status = "AUTO_REJECT"
        hard_breaker_triggered = True
    # 2. Discrepancies, Tampering, Payout Caps, or Elevated Risk -> HUMAN_REVIEW (ESCALATED / STANDARD)
    elif p1_breaker or composite_score >= 0.20:
        status = "HUMAN_REVIEW"
        hard_breaker_triggered = False
    # 3. Clean Invoices -> AUTO_APPROVE
    else:
        status = "AUTO_APPROVE"
        hard_breaker_triggered = False

    return {
        "status": status,
        "composite_risk_score": composite_score,
        "pillar_1_trust_score": p1_score,
        "pillar_2_math_score": p2_score,
        "hard_breaker_triggered": hard_breaker_triggered,
        "escalation_triggered": p1_breaker or (composite_score >= 0.60),
        "audit_reasons": all_reasons,
        "reason_codes": all_codes,
    }
