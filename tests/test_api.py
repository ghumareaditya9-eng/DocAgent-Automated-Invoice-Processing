import pytest
from unittest.mock import patch, MagicMock
from fastapi.testclient import TestClient
from api.main import app, JOBS_STORE


@pytest.fixture
def client():
    return TestClient(app)


def test_health_check(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


def test_process_sync_invoice(client):
    mock_result = {
        "extracted_data": {
            "vendor_name": "Test Vendor",
            "invoice_number": "INV-100",
            "total_amount": 250.0,
            "subtotal": 250.0,
            "tax_amount": 0.0,
            "line_items": [],
        },
        "decision": "auto_approve",
        "approval_level": "auto",
        "risk_score": 0.05,
        "decision_reasoning": "Clean invoice",
        "verification_level": "full",
        "file_hash": "a" * 64,
        "anomalies": [],
        "validation_results": [],
        "audit_trail": [],
        "is_duplicate": False,
        "is_near_duplicate": False,
        "reason_codes": [],
        "escalation_triggered": False,
    }

    with patch("api.main.agent.invoke", return_value=mock_result), \
         patch("api.main.agent.get_state") as mock_get_state:
        state_mock = MagicMock()
        state_mock.tasks = []
        mock_get_state.return_value = state_mock

        files = {"file": ("test_invoice.txt", b"Vendor: Test Vendor\nTotal: 250.00\nInv: INV-100", "text/plain")}
        response = client.post("/process", files=files)

        assert response.status_code == 200
        data = response.json()
        assert data["decision"] == "auto_approve"
        assert "reason_codes" in data


def test_process_async_202_accepted(client):
    files = {"file": ("async_invoice.txt", b"Vendor: Async Corp\nTotal: 1200.00\nInv: ASYNC-001", "text/plain")}
    response = client.post("/process?async_mode=true", files=files)

    assert response.status_code == 202
    data = response.json()
    assert "job_id" in data
    assert data["status"] == "processing"
    assert "/jobs/" in data["check_status_url"]

    job_id = data["job_id"]
    # Poll job status
    job_resp = client.get(f"/jobs/{job_id}")
    assert job_resp.status_code == 200
    job_data = job_resp.json()
    assert job_data["job_id"] == job_id
    assert job_data["status"] in ["processing", "completed"]


def test_process_dedicated_async_endpoint(client):
    files = {"file": ("async_endpoint.txt", b"Vendor: Cloud Corp\nTotal: 500.00\nInv: CLOUD-123", "text/plain")}
    response = client.post("/process/async", files=files)

    assert response.status_code == 202
    data = response.json()
    assert "job_id" in data


def test_list_jobs_endpoint(client):
    response = client.get("/jobs")
    assert response.status_code == 200
    data = response.json()
    assert "jobs" in data
    assert "total" in data
