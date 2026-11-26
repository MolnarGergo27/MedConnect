from pydantic import BaseModel, ConfigDict, Field
from uuid import UUID
from datetime import datetime

class MedicalRecordCreate(BaseModel):
    patient_id: UUID
    doctor_id: UUID
    slot_id: UUID
    diagnosis_code: str = Field(pattern="^[A-Z][0-9]{2}(\\.[0-9A-Z]{1,4})?$")
    clinical_notes: str

class MedicalRecordResponse(MedicalRecordCreate):
    id: UUID
    created_at: datetime
    
    model_config = ConfigDict(from_attributes=True)