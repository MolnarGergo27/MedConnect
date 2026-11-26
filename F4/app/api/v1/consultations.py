from uuid import UUID
from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect, status

from app.core.security import SESSION_COOKIE_NAME
from app.core.exceptions import ProblemException
from app.services.slot_service import slot_service
from app.services.auth_service import auth_service
from app.services.chat_service import chat_manager
from app.schemas import AppointmentStatus, UserRole

router = APIRouter(tags=["Consultations"])

@router.websocket('/consultations/{session_id}/chat')
async def consultation(websocket: WebSocket, session_id: UUID, session_token: str | None = Query(default=None)) -> None:
    token = websocket.cookies.get(SESSION_COOKIE_NAME) or session_token
    if not token:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Authentication required")
        return
    
    try:
        user = auth_service.get_user_by_session(token)
    except ProblemException:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Authentication required")
        return
    
    slot = slot_service.get_slot(session_id)
    if slot is None or slot.status != AppointmentStatus.BOOKED:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Consultation slot is not active or booked.")
        return
    
    is_assigned_doctor = (user.role == UserRole.DOCTOR and user.profile_id == slot.doctor_id)
    is_assigned_patient = (user.role == UserRole.PATIENT and user.profile_id == slot.patient_id)
    
    if not (is_assigned_doctor or is_assigned_patient):
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Forbidden: not a participant of this consultation.")
        return
    
    await chat_manager.connect(session_id, websocket, user)
    try:
        while True:
            text = await websocket.receive_text()
            await chat_manager.broadcast(session_id, user, text)
    except WebSocketDisconnect:
        chat_manager.disconnect(session_id, websocket)