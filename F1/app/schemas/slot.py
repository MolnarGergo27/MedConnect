from pydantic import BaseModel, ConfigDict, Field, model_validator
from uuid import UUID
from datetime import datetime
from typing import Self
from enum import StrEnum

from app.schemas.link import LinkObject

class AppointmentStatus(StrEnum):
    AVAILABLE = "available"
    BOOKED = "booked"
    CANCELLED = "cancelled"
    COMPLETED = "completed"
    NO_SHOW = "no_show"

class AppointmentSlotCreate(BaseModel):
    doctor_id: UUID
    start_time: datetime
    end_time: datetime
    
    @model_validator(mode="after")
    def validate_time_range(self) -> Self:
        if self.end_time <= self.start_time:
            raise ValueError("end_time must be strictly after start_time")
        return self
    
class AppointmentSlotResponse(AppointmentSlotCreate):
    id: UUID
    patient_id: UUID | None = None
    status: AppointmentStatus = AppointmentStatus.AVAILABLE
    links: dict[str, LinkObject] = Field(default_factory=dict, serialization_alias="_links")
    
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)
    
class SlotBookingRequest(BaseModel):
    patient_id: UUID
    
class SlotBatchCreateRequest(BaseModel):
    slots: list[AppointmentSlotCreate] = Field(min_length=1)