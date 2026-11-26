import math
from uuid import UUID, uuid4

from app.schemas.doctor import DoctorProfileCreate, DoctorProfileResponse
from app.schemas.pagination import PaginatedResponse

class DoctorService():
    def __init__(self):
        self._doctors: dict[UUID, DoctorProfileResponse] = {}
        
    def create_doctor(self, data: DoctorProfileCreate) -> DoctorProfileResponse:
        new_doctor = DoctorProfileResponse(
            id = uuid4(),
            **data.model_dump()
        )
        self._doctors[new_doctor.id] = new_doctor
        return new_doctor
    
    def list_doctors(self, page: int = 1, limit: int = 20, specialty: str | None = None) -> PaginatedResponse[DoctorProfileResponse]:
        if specialty is None:
            filtered = list(self._doctors.values())
        else:
            target_specialty = specialty.lower()
            filtered = [doc for doc in self._doctors.values() if doc.specialty.lower() == target_specialty]
            
        total = len(filtered)
        pages = math.ceil(total / limit) if total > 0 else 0
        offset = (page - 1) * limit
        
        items = filtered[offset : offset + limit]
        
        response = PaginatedResponse(items = items, total = total, page = page, limit = limit, pages = pages)
        
        return response

doctor_service = DoctorService()
def get_doctor_service() -> DoctorService: return doctor_service