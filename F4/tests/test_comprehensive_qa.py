import pytest
from datetime import timedelta, datetime, timezone
from fastapi.testclient import TestClient
from uuid import uuid4, UUID

import app.core.abac as abac_module
from app.services.slot_service import SlotService
from app.services.record_service import RecordService
from app.services.audit_service import KafkaAuditProducer
from app.core.abac import authorize_record_create, authorize_record_read
from app.core.exceptions import ProblemException
from app.core.rate_limit import SlidingWindowRateLimiter, rate_limiter
from app.schemas.slot import AppointmentSlotCreate, AppointmentSlotResponse, AppointmentStatus
from app.schemas.record import MedicalRecordCreate
from app.schemas.auth import UserRole, CurrentUser
from app.main import app

@pytest.mark.unit
def test_unit_slot_service_overlap_and_idempotency():
    service = SlotService()
    doctor_id = uuid4()
    start = datetime(2026, 11, 25, 10, 0, tzinfo=timezone.utc)
    end = datetime(2026, 11, 25, 11, 0, tzinfo=timezone.utc)
    
    slot_data = AppointmentSlotCreate(doctor_id=doctor_id, start_time=start, end_time=end)
    created = service.create_slot(slot_data)
    
    assert created.doctor_id == doctor_id
    assert service._has_overlap(doctor_id, end, end + timedelta(hours=1)) is False
    assert service._has_overlap(doctor_id, start + timedelta(minutes=30), end + timedelta(minutes=30)) is True
    
    overlapping_data = AppointmentSlotCreate(
        doctor_id=doctor_id,
        start_time=start + timedelta(minutes=15),
        end_time=end + timedelta(minutes=15)
    )
    
    with pytest.raises(ProblemException) as exc_info:
        service.create_slot(overlapping_data)
        
    assert exc_info.value.status_code == 409
    
    patient_1 = uuid4()
    patient_2 = uuid4()
        
    booked_1 = service.book_slot(created.id, patient_id=patient_1)
    booked_2 = service.book_slot(created.id, patient_id=patient_1)
    
    assert booked_1.id == booked_2.id
    assert booked_2.patient_id == patient_1
    
    with pytest.raises(ProblemException) as exc_info:
        service.book_slot(created.id, patient_id=patient_2)
        
    assert exc_info.value.status_code == 409
    
    
@pytest.mark.unit
def test_unit_abac_rules():
    inside_hours = datetime(2026, 11, 25, 10, 0, tzinfo=timezone.utc)
    outside_hours = datetime(2026, 11, 25, 22, 0, tzinfo=timezone.utc)
    
    patient_id = uuid4()
    patient = CurrentUser(id=patient_id, email="patient@test.local", role=UserRole.PATIENT, profile_id=patient_id, auth_method="session")
    
    result = authorize_record_read(patient, patient_id, slots=[])
    
    assert result == patient_id
    
    other_patient_id = uuid4()
    with pytest.raises(ProblemException) as exc_info:
        authorize_record_read(patient, other_patient_id, slots=[])
        
    assert exc_info.value.status_code == 403
    
    doctor_id = uuid4()
    doctor = CurrentUser(id=doctor_id, email="doctor@test.local", role=UserRole.DOCTOR, profile_id=doctor_id, auth_method="session")
    
    with pytest.raises(ProblemException) as exc_info:
        authorize_record_read(doctor, patient_id, slots=[])
    
    assert exc_info.value.status_code == 403
    
    payload = MedicalRecordCreate(patient_id=patient_id, doctor_id=doctor_id, slot_id=uuid4(), diagnosis_code="J06.9", clinical_notes="Test")
    
    with pytest.raises(ProblemException) as exc_info:
        authorize_record_create(doctor, payload=payload, slot=None, now=inside_hours)
    
    assert exc_info.value.status_code == 403
    
    slot = AppointmentSlotResponse(
        id=uuid4(), 
        doctor_id=doctor.profile_id,
        patient_id=patient_id,
        start_time=inside_hours,
        end_time=inside_hours + timedelta(hours=1),
        status=AppointmentStatus.BOOKED
    )
    
    with pytest.raises(ProblemException) as exc_info:
        authorize_record_create(doctor, payload=payload, slot=slot, now=outside_hours)
        
    assert exc_info.value.status_code == 403
    
    
@pytest.mark.unit    
def test_unit_sliding_window_rate_limiter():
    limiter = SlidingWindowRateLimiter()
    
    for i in range(3):
        allowed, remaining, retry_after = limiter.check_rate_limit("10.0.0.1", "test_bucket", max_requests=3, window_seconds=60)
        
        assert allowed is True
        assert remaining == 2 - i
        assert retry_after == 0
        
    allowed, remaining, retry_after = limiter.check_rate_limit("10.0.0.1", "test_bucket", max_requests=3, window_seconds=60)
    assert allowed is False
    assert remaining == 0
    assert retry_after >= 1
    
    limiter.reset()
    
    allowed, remaining, retry_after = limiter.check_rate_limit("10.0.0.1", "test_bucket", max_requests=3, window_seconds=60)
    assert allowed is True
    assert remaining == 2
 
    
@pytest.mark.integration
def test_integration_booking_record_and_audit_flow():
    slots = SlotService()
    records = RecordService()
    audit = KafkaAuditProducer()
    
    doctor_id = uuid4()
    patient_id = uuid4()
    start = datetime(2026, 11, 25, 10, 0, tzinfo=timezone.utc)
    end = datetime(2026, 11, 25, 11, 0, tzinfo=timezone.utc)    
    
    slot = slots.create_slot(AppointmentSlotCreate(doctor_id=doctor_id, start_time=start, end_time=end))
    audit.publish_event(event_type="slot.created", actor_id=str(doctor_id), actor_role="doctor", resource_type="slot", resource_id=str(slot.id))
    
    booked = slots.book_slot(slot.id, patient_id)
    assert booked.status == AppointmentStatus.BOOKED
    assert booked.patient_id == patient_id
    
    audit.publish_event(event_type="slot.booked", actor_id=str(patient_id), actor_role="patient", resource_type="slot", resource_id=str(booked.id))
    
    rec_data = MedicalRecordCreate(patient_id=patient_id, doctor_id=doctor_id, slot_id=booked.id, diagnosis_code="I10", clinical_notes="Monitoring high blood pressure")
    record = records.create_record(rec_data)
    
    audit.publish_event(event_type="record.created", actor_id=str(doctor_id), actor_role="doctor", resource_type="record", resource_id=str(record.id))
    
    count = records.anonymize_patient_records(patient_id)
    
    assert count == 1
    assert records.list_records(patient_id=patient_id) == []
    all_records = records.list_records()
    assert len(all_records) == 1
    assert all_records[0].patient_id == UUID("00000000-0000-0000-0000-000000000000")
    assert all_records[0].diagnosis_code == "ANON"
    assert all_records[0].clinical_notes == "[ANONYMIZED UNDER GDPR ART. 17]"
    
    audit.publish_event(event_type="patient.anonymized", actor_id=str(patient_id), actor_role="patient", resource_type="patient", resource_id=str(patient_id))
    
    events = audit.replay_events()
    assert len(events) == 4
    assert [e["event_type"] for e in events] == ["slot.created", "slot.booked", "record.created", "patient.anonymized"]
    
    
@pytest.mark.functional
def test_functional_booking_lifecycle_and_rate_limiting():
    rate_limiter.reset()
    client = TestClient(app)
    
    doctor_id = str(uuid4())
    resp = client.post("/slots/batch", json={
        "slots": [{
            "doctor_id": doctor_id,
            "start_time": "2026-12-01T10:00:00Z",
            "end_time": "2026-12-01T11:00:00Z"
        }]
    })
    
    assert resp.status_code == 201
    slot_id = resp.json()[0]["id"]
    patient_1 = "22222222-2222-2222-2222-222222222222"
    patient_2 = "33333333-3333-3333-3333-333333333333"
    
    resp = client.put(f"/slots/{slot_id}/booking", json={"patient_id": patient_1})
    assert resp.status_code == 200
    assert resp.json()["status"] == "booked"
    assert resp.json()["patient_id"] == patient_1
    
    resp = client.delete(f"/slots/{slot_id}/booking")
    assert resp.status_code == 200
    assert resp.json()["status"] == "available"
    assert resp.json()["patient_id"] is None
    
    resp = client.put(f"/slots/{slot_id}/booking", json={"patient_id": patient_2})
    assert resp.status_code == 200
    assert resp.json()["status"] == "booked"
    assert resp.json()["patient_id"] == patient_2
    
    rate_limiter.reset()
    headers = {"X-Forwarded-For": "10.0.0.55"}
    
    for i in range(5):
        r = client.post("/auth/login", json={"email": "paci1@medconnect.local", "password": "wrong"}, headers=headers)
        assert r.status_code != 429
        
    r6 = client.post("/auth/login", json={"email": "paci1@medconnect.local", "password": "wrong"}, headers=headers)
    assert r6.status_code == 429
    assert "Retry-After" in r6.headers
    
    
@pytest.mark.contract
def test_consumer_driven_contracts(monkeypatch):
    rate_limiter.reset()
    client = TestClient(app)
    
    SLOT_CONTRACT_FIELDS = {"id", "doctor_id", "patient_id", "start_time", "end_time", "status", "_links"}
    RECORD_CONTRACT_FIELDS = {"id", "patient_id", "doctor_id", "slot_id", "diagnosis_code", "clinical_notes", "created_at"}
    
    doctor_id = "11111111-1111-1111-1111-111111111111"
    patient_id = "22222222-2222-2222-2222-222222222222"
    
    resp = client.post("/slots/batch", json={"slots": [{"doctor_id": doctor_id, "start_time": "2026-12-15T10:00:00Z", "end_time": "2026-12-15T11:00:00Z"}]})
    slot_id = resp.json()[0]["id"]
    
    book_resp = client.put(f"/slots/{slot_id}/booking", json={"patient_id": patient_id})
    slot_json = book_resp.json()
    
    assert SLOT_CONTRACT_FIELDS.issubset(slot_json.keys())
    assert isinstance(slot_json["_links"], dict)
    assert "self" in slot_json["_links"]
    assert {"href", "method"}.issubset(slot_json["_links"]["self"].keys())
    assert isinstance(datetime.fromisoformat(slot_json["start_time"]), datetime)
    assert isinstance(datetime.fromisoformat(slot_json["end_time"]), datetime)
    
    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 15, 10, 30, tzinfo=timezone.utc)
        
    monkeypatch.setattr(abac_module, "datetime", FixedDatetime)
    
    login_resp = client.post("/auth/login", json = {"email": "dr.kovacs@medconnect.local", "password": "Doctor123!"})
    assert login_resp.status_code == 200
    
    rec_resp = client.post("/records", json = {
        "patient_id": patient_id,
        "doctor_id": doctor_id,
        "slot_id": slot_id,
        "diagnosis_code": "J06.9",
        "clinical_notes": "Contract test clinical note"
    })
    assert rec_resp.status_code == 201
    record_json = rec_resp.json()
    
    assert RECORD_CONTRACT_FIELDS.issubset(record_json.keys())
    assert isinstance(datetime.fromisoformat(record_json["created_at"]), datetime)