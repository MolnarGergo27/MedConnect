import logging
from datetime import datetime, timezone
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.core.abac import authorize_record_create
from app.core.exceptions import ProblemException
from app.core.logging_filter import PIIMaskingFilter
from app.core.rate_limit import rate_limiter
from app.schemas.auth import CurrentUser, UserRole
from app.schemas.record import MedicalRecordCreate
from app.schemas.slot import AppointmentSlotResponse, AppointmentStatus
from app.services.auth_service import auth_service
from app.services.record_service import record_service
from app.services.slot_service import slot_service

DOCTOR_ID = UUID("11111111-1111-1111-1111-111111111111")
PATIENT_1_ID = UUID("22222222-2222-2222-2222-222222222222")
PATIENT_2_ID = UUID("33333333-3333-3333-3333-333333333333")
HEADERS_V1 = {"Accept": "application/vnd.med.v1+json"}


@pytest.fixture(autouse=True)
def reset_state():
    """Sets clean in-memory state before tests."""
    slot_service._slots.clear()
    record_service._records.clear()
    auth_service.__init__()
    rate_limiter.reset()
    yield

def _create_and_book_slot(client: TestClient, doctor_id: UUID, patient_id: UUID) -> str:
    batch_res = client.post(
        "/slots/batch",
        headers=HEADERS_V1,
        json={
            "slots": [
                {
                    "doctor_id": str(doctor_id),
                    "start_time": "2026-11-20T10:00:00Z",
                    "end_time": "2026-11-20T10:30:00Z",
                }
            ]
        },
    )
    assert batch_res.status_code == 201
    slot_id = batch_res.json()[0]["id"]

    book_res = client.put(
        f"/slots/{slot_id}/booking",
        headers=HEADERS_V1,
        json={"patient_id": str(patient_id)},
    )
    assert book_res.status_code == 200
    return slot_id

def test_session_oauth_and_basic_auth_flows():
    with TestClient(app) as client:
        # 1. Endpoint without authentication -> 401
        unauth = client.get("/auth/me", headers=HEADERS_V1)
        assert unauth.status_code == 401

        # 2. Session login + HttpOnly cookie check
        login = client.post(
            "/auth/login",
            headers=HEADERS_V1,
            json={"email": "paci1@medconnect.local", "password": "Patient123!"},
        )
        assert login.status_code == 200
        assert "httponly" in login.headers.get("set-cookie", "").lower()

        me = client.get("/auth/me", headers=HEADERS_V1)
        assert me.status_code == 200
        assert me.json()["email"] == "paci1@medconnect.local"

        client.post("/auth/logout", headers=HEADERS_V1)
        assert client.get("/auth/me", headers=HEADERS_V1).status_code == 401

        # 3. OAuth 2.0 flow + CSRF state check
        oauth_init = client.get("/auth/oauth/login", headers=HEADERS_V1).json()
        bad_state = client.get(
            "/auth/oauth/callback",
            headers=HEADERS_V1,
            params={"code": "valid-doctor-code", "state": "forged-state"},
        )
        assert bad_state.status_code == 400

        good_oauth = client.get(
            "/auth/oauth/callback",
            headers=HEADERS_V1,
            params={"code": "valid-doctor-code", "state": oauth_init["state"]},
        )
        assert good_oauth.status_code == 200
        assert good_oauth.json()["user"]["auth_method"] == "oauth2"

        # 4. Basic Auth admin endpoint
        assert client.get("/admin/system-status", headers=HEADERS_V1).status_code == 401
        admin_res = client.get(
            "/admin/system-status",
            headers=HEADERS_V1,
            auth=("admin", "medconnect-admin-2026"),
        )
        assert admin_res.status_code == 200
        assert admin_res.json()["auth_method"] == "basic"


def test_owasp_bola_and_bfla_on_medical_records(monkeypatch):
    # Set appointment window 10:00 UTC, it is deterministic
    import app.core.abac as abac_module

    fixed_now = datetime(2026, 11, 19, 10, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(
        abac_module,
        "datetime",
        type("FixedDatetime", (), {"now": staticmethod(lambda tz=None: fixed_now)}),
    )

    with TestClient(app) as client:
        slot_id = _create_and_book_slot(client, DOCTOR_ID, PATIENT_1_ID)

        # BFLA test: Patient can not create medical record -> 403 Forbidden
        client.post(
            "/auth/login",
            headers=HEADERS_V1,
            json={"email": "paci1@medconnect.local", "password": "Patient123!"},
        )
        bfla_res = client.post(
            "/records",
            headers=HEADERS_V1,
            json={
                "patient_id": str(PATIENT_1_ID),
                "doctor_id": str(DOCTOR_ID),
                "slot_id": slot_id,
                "diagnosis_code": "I10",
                "clinical_notes": "Önkényes bejegyzés",
            },
        )
        assert bfla_res.status_code == 403

        # Doctor logins and creates Patient1 records -> 201 Created
        client.post(
            "/auth/login",
            headers=HEADERS_V1,
            json={"email": "dr.kovacs@medconnect.local", "password": "Doctor123!"},
        )
        create_res = client.post(
            "/records",
            headers=HEADERS_V1,
            json={
                "patient_id": str(PATIENT_1_ID),
                "doctor_id": str(DOCTOR_ID),
                "slot_id": slot_id,
                "diagnosis_code": "J06.9",
                "clinical_notes": "Akut felső légúti fertőzés",
            },
        )
        assert create_res.status_code == 201

        # ABAC handling connection test: Doctor can't query Patient2 records (no joint appointment) -> 403
        no_rel = client.get(
            f"/records?patient_id={PATIENT_2_ID}",
            headers=HEADERS_V1,
        )
        assert no_rel.status_code == 403

        # BOLA test: Patient2 can't read Patient1 records -> 403 Forbidden
        client.post(
            "/auth/login",
            headers=HEADERS_V1,
            json={"email": "paci2@medconnect.local", "password": "Patient123!"},
        )
        bola_res = client.get(
            f"/records?patient_id={PATIENT_1_ID}",
            headers=HEADERS_V1,
        )
        assert bola_res.status_code == 403


def test_abac_clinic_hours_enforcement():
    doctor = CurrentUser(
        id=DOCTOR_ID,
        email="dr.kovacs@medconnect.local",
        role=UserRole.DOCTOR,
        profile_id=DOCTOR_ID,
        auth_method="session",
    )
    payload = MedicalRecordCreate(
        patient_id=PATIENT_1_ID,
        doctor_id=DOCTOR_ID,
        slot_id=UUID("44444444-4444-4444-4444-444444444444"),
        diagnosis_code="I10",
        clinical_notes="Éjszakai módosítási kísérlet",
    )
    slot = AppointmentSlotResponse(
        id=payload.slot_id,
        doctor_id=DOCTOR_ID,
        patient_id=PATIENT_1_ID,
        start_time=datetime(2026, 11, 20, 10, 0, tzinfo=timezone.utc),
        end_time=datetime(2026, 11, 20, 10, 30, tzinfo=timezone.utc),
        status=AppointmentStatus.BOOKED,
    )

    after_hours = datetime(2026, 11, 19, 22, 30, tzinfo=timezone.utc)
    with pytest.raises(ProblemException) as exc_info:
        authorize_record_create(doctor, payload, slot, now=after_hours)
    assert exc_info.value.status_code == 403


def test_cors_pii_masking_and_gdpr_right_to_be_forgotten():
    # 1. PII & PHI Log Masking filter test
    pii_filter = PIIMaskingFilter()
    log_record = logging.LogRecord(
        name="medconnect.audit",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="User paci1@medconnect.local (TAJ: 123-456-789) updated clinical_notes='Súlyos hipertónia'",
        args=(),
        exc_info=None,
    )
    pii_filter.filter(log_record)
    assert "paci1@medconnect.local" not in log_record.msg
    assert "123-456-789" not in log_record.msg
    assert "[REDACTED_EMAIL]" in log_record.msg
    assert "[REDACTED_TAJ]" in log_record.msg
    assert "[REDACTED]" in log_record.msg

    # 2. Strict CORS check (allowed vs strange origin)
    with TestClient(app) as client:
        allowed_cors = client.options(
            "/doctors",
            headers={
                "Origin": "https://app.medconnect.local",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert allowed_cors.headers.get("access-control-allow-origin") == "https://app.medconnect.local"

        blocked_cors = client.options(
            "/doctors",
            headers={
                "Origin": "https://evil-attacker.com",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert "access-control-allow-origin" not in blocked_cors.headers

        # 3. GDPR Art. 17 - Right to be forgotten anonymizing
        record_service.create_record(
            MedicalRecordCreate(
                patient_id=PATIENT_1_ID,
                doctor_id=DOCTOR_ID,
                slot_id=UUID("55555555-5555-5555-5555-555555555555"),
                diagnosis_code="E11",
                clinical_notes="2-es típusú diabétesz",
            )
        )

        gdpr_res = client.delete(
            f"/admin/patients/{PATIENT_1_ID}/gdpr-forget",
            headers=HEADERS_V1,
            auth=("admin", "medconnect-admin-2026"),
        )
        assert gdpr_res.status_code == 200
        assert gdpr_res.json()["anonymized_records_count"] == 1

        # Validation: The record is anonymized, patient can't login anymore
        stored_records = record_service.list_records()
        assert stored_records[0].diagnosis_code == "ANON"
        assert stored_records[0].clinical_notes == "[ANONYMIZED UNDER GDPR ART. 17]"

        login_after_forget = client.post(
            "/auth/login",
            headers=HEADERS_V1,
            json={"email": "paci1@medconnect.local", "password": "Patient123!"},
        )
        assert login_after_forget.status_code == 401