import pytest
from datetime import timedelta, datetime, timezone
from fastapi.testclient import TestClient
from uuid import uuid4, UUID

import app.core.abac as abac_module
from app.services.slot_service import SlotService
from app.services.soap_service import TajSoapService, validate_hungarian_taj_checksum, validate_soap_xml_against_xsd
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
    

@pytest.mark.unit
def test_unit_taj_cdv_and_soap_service():
    service = TajSoapService()

    # 1. TAJ CDV checksum test
    assert validate_hungarian_taj_checksum("123456788") is True
    assert validate_hungarian_taj_checksum("037-687-210") is True
    assert validate_hungarian_taj_checksum("037 687 210") is True
    assert validate_hungarian_taj_checksum("123456789") is False
    assert validate_hungarian_taj_checksum("12345678") is False
    assert validate_hungarian_taj_checksum("12345678a") is False

    # 2. WSDL 1.1 generating test
    wsdl_doc = service.get_wsdl("http://medconnect.local/soap/taj")
    assert '<wsdl:service name="TajValidationService">' in wsdl_doc
    assert '<xsd:element name="ValidateTajRequest" type="med:ValidateTajRequestType"/>' in wsdl_doc

    base_soap = b"""<?xml version="1.0" encoding="UTF-8"?>
    <soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"
                   xmlns:med="http://medconnect.local/soap/taj">
        <soap:Body>
            <med:ValidateTajRequest>
                <med:patientId>550e8400-e29b-41d4-a716-446655440000</med:patientId>
                <med:tajNumber>123-456-788</med:tajNumber>
                <med:requestTimestamp>2026-11-22T10:54:00Z</med:requestTimestamp>
            </med:ValidateTajRequest>
        </soap:Body>
    </soap:Envelope>"""

    # 3. Valid, active (GREEN) legal relationship
    status, resp = service.process_soap_request(base_soap)
    assert status == 200
    assert "<med:isValidTaj>true</med:isValidTaj>" in resp
    assert "<med:insuranceStatus>ACTIVE</med:insuranceStatus>" in resp
    assert "<med:lampColor>GREEN</med:lampColor>" in resp

    # 4. Suspended (RED) legal relationship
    suspended_soap = base_soap.replace(b"123-456-788", b"037 687 210")
    status, resp = service.process_soap_request(suspended_soap)
    assert status == 200
    assert "<med:isValidTaj>true</med:isValidTaj>" in resp
    assert "<med:insuranceStatus>SUSPENDED</med:insuranceStatus>" in resp
    assert "<med:lampColor>RED</med:lampColor>" in resp

    # 5. Not registered but correct CDV TAJ -> default ACTIVE / GREEN
    unknown_valid_taj = b"000000000"  # 0 % 10 == 0
    unknown_soap = base_soap.replace(b"123-456-788", unknown_valid_taj)
    status, resp = service.process_soap_request(unknown_soap)
    assert status == 200
    assert "<med:insuranceStatus>ACTIVE</med:insuranceStatus>" in resp
    assert "<med:lampColor>GREEN</med:lampColor>" in resp

    # 6. Wrong CDV checksum -> valid SOAP response, INVALID_CHECKSUM + RED
    bad_cdv_soap = base_soap.replace(b"123-456-788", b"123-456-789")
    status, resp = service.process_soap_request(bad_cdv_soap)
    assert status == 200
    assert "<med:isValidTaj>false</med:isValidTaj>" in resp
    assert "<med:insuranceStatus>INVALID_CHECKSUM</med:insuranceStatus>" in resp
    assert "<med:lampColor>RED</med:lampColor>" in resp

    # 7. XSD validation errors (wrong UUID, wrong dateTime, wrong XML) -> 400 + SOAP Fault
    bad_uuid_soap = base_soap.replace(b"550e8400-e29b-41d4-a716-446655440000", b"not-a-uuid")
    status, resp = service.process_soap_request(bad_uuid_soap)
    assert status == 400
    assert "<faultcode>soap:Client</faultcode>" in resp
    assert "XSD Validation Error:" in resp

    bad_dt_soap = base_soap.replace(b"2026-11-22T10:54:00Z", b"2026-11-22")
    status, resp = service.process_soap_request(bad_dt_soap)
    assert status == 400
    assert "XSD Validation Error:" in resp
 
    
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