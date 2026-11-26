from fastapi import APIRouter, Depends, status, Request, Response
from uuid import UUID

from app.schemas.record import MedicalRecordResponse, MedicalRecordCreate
from app.services.record_service import get_record_service, RecordService, records_to_csv, records_to_xml

router = APIRouter(prefix = "/records", tags=["Records"])

@router.post('', status_code=status.HTTP_201_CREATED)
def create_records(payload: MedicalRecordCreate, response: Response, service: RecordService = Depends(get_record_service)) -> MedicalRecordResponse:
    response.headers["Cache-Control"] = "no-store"
    return service.create_record(payload)

@router.get('', status_code=status.HTTP_200_OK, response_model=None)
def get_records(request: Request, response: Response, patient_id: UUID | None = None, service: RecordService = Depends(get_record_service)) -> MedicalRecordResponse | Response:
    records = service.list_records(patient_id)
    accept_header = request.headers.get("accept", "").lower()
    
    if "text/csv" in accept_header:
        return Response(content=records_to_csv(records), media_type="text/csv", headers={"Cache-Control": "no-store"})
    elif "text/xml" in accept_header or "application/xml" in accept_header:
        return Response(content=records_to_xml(records), media_type="application/xml", headers={"Cache-Control": "no-store"})
    else:
        response.headers["Cache-Control"] = "no-store"
        return records
    