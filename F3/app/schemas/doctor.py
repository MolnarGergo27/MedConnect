from pydantic import BaseModel, Field, ConfigDict
from uuid import UUID

class DoctorProfileCreate(BaseModel):
    full_name: str
    specialty: str
    clinic_address: str
    is_active: bool = Field(default=True)
    
class DoctorProfileResponse(DoctorProfileCreate):
    id: UUID
    
    model_config = ConfigDict(from_attributes=True)