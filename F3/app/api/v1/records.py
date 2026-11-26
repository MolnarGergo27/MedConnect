from fastapi import APIRouter, Depends, status, Request, Response
from uuid import UUID

from app.schemas.record import MedicalRecordResponse, MedicalRecordCreate
from app.schemas.auth import CurrentUser
from app.services.record_service import get_record_service, RecordService, records_to_csv, records_to_xml
from app.services.slot_service import SlotService, get_slot_service
from app.core.abac import authorize_record_create, authorize_record_read
from app.core.security import get_current_user
from app.services.audit_service import audit_producer

router = APIRouter(prefix = "/records", tags=["Records"])

@router.post('', status_code=status.HTTP_201_CREATED)
def create_records(payload: MedicalRecordCreate, response: Response, service: RecordService = Depends(get_record_service), current_user: CurrentUser = Depends(get_current_user), slot_service: SlotService = Depends(get_slot_service)) -> MedicalRecordResponse:
    slot = slot_service.get_slot(payload.slot_id)
    authorize_record_create(current_user, payload, slot)
    
    response.headers["Cache-Control"] = "no-store"
    record = service.create_record(payload)
    audit_producer.publish_event(event_type="RECORD_CREATED", actor_id=str(current_user.id), actor_role=current_user.role, resource_type="medical_record", resource_id=str(record.id))
    
    return service.create_record(payload)

@router.get('', status_code=status.HTTP_200_OK, response_model=None)
def get_records(request: Request, response: Response, patient_id: UUID | None = None, service: RecordService = Depends(get_record_service), current_user: CurrentUser = Depends(get_current_user), slot_service: SlotService = Depends(get_slot_service)) -> list[MedicalRecordResponse] | Response:
    effective_patient_id = authorize_record_read(current_user, patient_id, slot_service.list_slots())
    records = service.list_records(effective_patient_id)
    accept_header = request.headers.get("accept", "").lower()
    
    audit_producer.publish_event(event_type="RECORD_READ", actor_id=str(current_user.id), actor_role=current_user.role, resource_type="medical_record", resource_id=str(effective_patient_id or "all"), metadata={"returned_count": len(records)})
    if "text/csv" in accept_header:
        return Response(content=records_to_csv(records), media_type="text/csv", headers={"Cache-Control": "no-store"})
    elif "text/xml" in accept_header or "application/xml" in accept_header:
        return Response(content=records_to_xml(records), media_type="application/xml", headers={"Cache-Control": "no-store"})
    else:
        response.headers["Cache-Control"] = "no-store"
        return records