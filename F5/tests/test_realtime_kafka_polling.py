import asyncio
from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.main import app
from app.core.exceptions import ProblemException
from app.core.rate_limit import rate_limiter
from app.services.audit_service import audit_producer
from app.services.auth_service import auth_service
from app.services.chat_service import chat_manager
from app.services.lab_order_service import lab_order_service
from app.services.notification_service import notification_dispatcher
from app.services.record_service import record_service
from app.services.slot_service import slot_service

DOCTOR_ID = UUID("11111111-1111-1111-1111-111111111111")
PATIENT_1_ID = UUID("22222222-2222-2222-2222-222222222222")
PATIENT_2_ID = UUID("33333333-3333-3333-3333-333333333333")
HEADERS_V1 = {"Accept": "application/vnd.med.v1+json"}


@pytest.fixture(autouse=True)
def reset_all_services():
    slot_service._slots.clear()
    record_service._records.clear()
    lab_order_service._orders.clear()
    lab_order_service._results.clear()
    chat_manager._rooms.clear()
    chat_manager._history.clear()
    audit_producer._event_log.clear()
    notification_dispatcher._sent_notifications.clear()
    auth_service.__init__()
    rate_limiter.reset()
    yield


def _setup_booked_slot(client: TestClient) -> str:
    batch_res = client.post(
        "/slots/batch",
        headers=HEADERS_V1,
        json={
            "slots": [
                {
                    "doctor_id": str(DOCTOR_ID),
                    "start_time": "2026-11-21T10:00:00Z",
                    "end_time": "2026-11-21T10:30:00Z",
                }
            ]
        },
    )
    slot_id = batch_res.json()[0]["id"]
    client.put(
        f"/slots/{slot_id}/booking",
        headers=HEADERS_V1,
        json={"patient_id": str(PATIENT_1_ID)},
    )
    return slot_id


def test_websocket_full_duplex_consultation_chat():
    doc_session, _ = auth_service.authenticate_session("dr.kovacs@medconnect.local", "Doctor123!")
    pat1_session, _ = auth_service.authenticate_session("paci1@medconnect.local", "Patient123!")
    pat2_session, _ = auth_service.authenticate_session("paci2@medconnect.local", "Patient123!")

    with TestClient(app) as client:
        slot_id = _setup_booked_slot(client)

        # Unauthorized patient (Patient 2) deny -> WS_1008_POLICY_VIOLATION
        with pytest.raises(WebSocketDisconnect) as exc_info:
            with client.websocket_connect(f"/consultations/{slot_id}/chat?session_token={pat2_session}"):
                pass
        assert exc_info.value.code == 1008

        # Full-duplex message exchange between doctor and patient 
        with client.websocket_connect(f"/consultations/{slot_id}/chat?session_token={doc_session}") as ws_doc:
            doc_hist = ws_doc.receive_json()
            assert doc_hist["type"] == "history"

            with client.websocket_connect(f"/consultations/{slot_id}/chat?session_token={pat1_session}") as ws_pat:
                pat_hist = ws_pat.receive_json()
                assert pat_hist["type"] == "history"

                ws_doc.send_text("Jó napot! Milyen tüneteket tapasztal?")
                msg_to_doc = ws_doc.receive_json()
                msg_to_pat = ws_pat.receive_json()
                assert msg_to_pat["content"] == "Jó napot! Milyen tüneteket tapasztal?"
                assert msg_to_doc["sender_role"] == "doctor"

                ws_pat.send_text("Köszönöm doktor úr, már sokkal jobban vagyok.")
                reply_to_doc = ws_doc.receive_json()
                reply_to_pat = ws_pat.receive_json()
                assert reply_to_doc["content"] == "Köszönöm doktor úr, már sokkal jobban vagyok."
                assert reply_to_pat["sender_role"] == "patient"


def test_kafka_audit_stream_and_replay(monkeypatch):
    import app.core.abac as abac_module

    fixed_now = datetime(2026, 11, 20, 10, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(
        abac_module,
        "datetime",
        type("FixedDatetime", (), {"now": staticmethod(lambda tz=None: fixed_now)}),
    )

    with TestClient(app) as client:
        slot_id = _setup_booked_slot(client)

        client.post(
            "/auth/login",
            headers=HEADERS_V1,
            json={"email": "dr.kovacs@medconnect.local", "password": "Doctor123!"},
        )
        client.post(
            "/records",
            headers=HEADERS_V1,
            json={
                "patient_id": str(PATIENT_1_ID),
                "doctor_id": str(DOCTOR_ID),
                "slot_id": slot_id,
                "diagnosis_code": "I10",
                "clinical_notes": "Vérnyomás stabil.",
            },
        )
        client.get(f"/records?patient_id={PATIENT_1_ID}", headers=HEADERS_V1)

        # Admin audit stream replay check
        audit_res = client.get(
            "/admin/audit-events",
            headers=HEADERS_V1,
            auth=("admin", "medconnect-admin-2026"),
        )
        assert audit_res.status_code == 200
        event_types = [e["event_type"] for e in audit_res.json()]
        assert "SLOT_BOOKED" in event_types
        assert "RECORD_CREATED" in event_types
        assert "RECORD_READ" in event_types


def test_lab_order_polling_and_exponential_backoff_retries():
    with TestClient(app) as client:
        order_res = client.post(
            "/lab-orders",
            headers=HEADERS_V1,
            json={
                "patient_id": str(PATIENT_1_ID),
                "doctor_id": str(DOCTOR_ID),
                "test_type": "Teljes vérkép",
            },
        )
        assert order_res.status_code == 201
        order_id = order_res.json()["id"]

        # Polling during process -> Retry-After: 2 header
        poll_res = client.get(f"/lab-orders/{order_id}/status", headers=HEADERS_V1)
        assert poll_res.status_code == 200
        assert poll_res.headers.get("retry-after") == "2"
        assert poll_res.json()["status"] == "processing"

        # Close processing -> COMPLETED + notification
        complete_res = client.post(
            f"/lab-orders/{order_id}/complete",
            headers=HEADERS_V1,
            json={"result_summary": "Minden érték a referenciatartományon belül."},
        )
        assert complete_res.status_code == 200
        assert complete_res.json()["status"] == "completed"
        assert complete_res.json()["notification"]["status"] == "delivered"

        done_poll = client.get(f"/lab-orders/{order_id}/status", headers=HEADERS_V1)
        assert done_poll.json()["status"] == "completed"
        assert "retry-after" not in done_poll.headers

    # Exponential Backoff + Jitter teszt: after 2 temporary error átmeneti the 3rd attempt is succesful
    attempts_counter = {"count": 0}

    async def flaky_sender(recipient_id: UUID, message: str) -> bool:
        attempts_counter["count"] += 1
        if attempts_counter["count"] < 3:
            raise ConnectionError("SMS gateway timeout")
        return True

    retry_result = asyncio.run(
        notification_dispatcher.send_with_retry(
            recipient_id=PATIENT_1_ID,
            message="Teszt értesítés",
            sender_fn=flaky_sender,
            max_retries=3,
            base_delay=0.01,
            max_delay=0.05,
        )
    )
    assert retry_result["status"] == "delivered"
    assert retry_result["attempts"] == 3
    assert len(retry_result["delays"]) == 2

    # Final error test: every attempt is unsuccessful -> 502 Bad Gateway ProblemException
    async def always_failing_sender(recipient_id: UUID, message: str) -> bool:
        raise ConnectionError("Gateway down")

    with pytest.raises(ProblemException) as exc_info:
        asyncio.run(
            notification_dispatcher.send_with_retry(
                recipient_id=PATIENT_1_ID,
                message="Sikertelen értesítés",
                sender_fn=always_failing_sender,
                max_retries=2,
                base_delay=0.01,
                max_delay=0.02,
            )
        )
    assert exc_info.value.status_code == 502