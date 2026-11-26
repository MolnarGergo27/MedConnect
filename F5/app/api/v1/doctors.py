from fastapi import APIRouter, Depends, status, Query, Response

from app.schemas.doctor import DoctorProfileCreate, DoctorProfileResponse
from app.services.doctor_service import get_doctor_service, DoctorService
from app.schemas.pagination import PaginatedResponse

router = APIRouter(prefix = "/doctors", tags=["Doctors"])

@router.post('', status_code=status.HTTP_201_CREATED)
def create_doctors(payload: DoctorProfileCreate, service: DoctorService = Depends(get_doctor_service)) -> DoctorProfileResponse:
    return service.create_doctor(payload)
    
@router.get('', status_code=status.HTTP_200_OK)
def get_doctors(response: Response, page: int = Query(default=1, ge=1), limit: int = Query(default=20, ge=1, le=100), specialty: str | None = None, service: DoctorService = Depends(get_doctor_service)) -> PaginatedResponse[DoctorProfileResponse]:
    response.headers["Cache-Control"] = "public, max-age=300"
    return service.list_doctors(page, limit, specialty)