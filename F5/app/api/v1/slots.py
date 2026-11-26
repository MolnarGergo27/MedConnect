from fastapi import APIRouter, Depends, status
from uuid import UUID

from app.services.slot_service import SlotService, get_slot_service
from app.services.audit_service import audit_producer
from app.core.rate_limit import rate_limit
from app.schemas.slot import AppointmentSlotResponse, AppointmentSlotCreate, SlotBatchCreateRequest, SlotBookingRequest

router = APIRouter(prefix = "/slots", tags=["Slots"])

@router.get('/', response_model_by_alias = True, status_code = status.HTTP_200_OK)
def get_slots(doctor_id: UUID | None = None, service: SlotService = Depends(get_slot_service)) -> list[AppointmentSlotResponse]:
    return service.list_slots(doctor_id)

@router.post('/', response_model_by_alias = True, status_code = status.HTTP_201_CREATED)
def create_slots(payload: AppointmentSlotCreate, service: SlotService = Depends(get_slot_service)) -> AppointmentSlotResponse:
    return service.create_slot(payload)
    
@router.post('/batch', response_model_by_alias = True, status_code = status.HTTP_201_CREATED)
def create_batch(payload: SlotBatchCreateRequest, service: SlotService = Depends(get_slot_service)) -> list[AppointmentSlotResponse]:
    return service.create_slots_batch(payload.slots)
    
@router.put('/{slot_id}/booking', response_model_by_alias = True, status_code = status.HTTP_200_OK, dependencies = [Depends(rate_limit("slot_booking", max_requests=10, window_seconds=60))])
def booking(slot_id: UUID, payload: SlotBookingRequest, service: SlotService = Depends(get_slot_service)) -> AppointmentSlotResponse:
    slot = service.book_slot(slot_id, payload.patient_id)
    audit_producer.publish_event(event_type="SLOT_BOOKED", actor_id=str(payload.patient_id), actor_role="patient", resource_type="appointment_slot", resource_id=str(slot.id))
    
    return slot
    
@router.delete('/{slot_id}/booking', response_model_by_alias = True, status_code = status.HTTP_200_OK)
def delete_booking(slot_id: UUID, service: SlotService = Depends(get_slot_service)) ->  AppointmentSlotResponse:
    slot = service.cancel_booking(slot_id)
    audit_producer.publish_event(event_type="SLOT_CANCELLED", actor_id="system", actor_role="system", resource_type="appointment_slot", resource_id=str(slot.id))
    
    return slot