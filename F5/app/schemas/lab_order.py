from pydantic import BaseModel, ConfigDict
from uuid import UUID
from datetime import datetime
from enum import StrEnum

class LabOrderStatus(StrEnum):
    ORDERED = "ordered"
    SAMPLE_COLLECTED = "sample_collected"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    PENDING = "pending"
    PROCESSING = "processing"
    FAILED = "failed"
    
class LabOrderStatusResponse(BaseModel):
    order_id: UUID
    status: LabOrderStatus
    poll_after_seconds: int
    result_summary: str | None = None
    
class LabOrderCompleteRequest(BaseModel):
    result_summary: str
    
class LabOrderCreate(BaseModel):
    patient_id: UUID
    doctor_id: UUID
    test_type: str
    
class LabOrderResponse(LabOrderCreate):
    id: UUID
    status: LabOrderStatus = LabOrderStatus.ORDERED
    result_summary: str | None = None
    ordered_at: datetime
    
    model_config = ConfigDict(from_attributes=True)