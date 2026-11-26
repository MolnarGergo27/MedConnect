from uuid import UUID, uuid4
from datetime import datetime

from app.schemas.slot import AppointmentSlotResponse, AppointmentStatus, AppointmentSlotCreate
from app.schemas.link import LinkObject
from app.core.exceptions import ProblemException

def build_slot_links(slot: AppointmentSlotResponse) -> AppointmentSlotResponse:    
    links: dict[str, LinkObject] = {
        "self": LinkObject(href = f"/slots/{slot.id}", method = "GET")
    }
        
    if slot.status == AppointmentStatus.AVAILABLE:
        links["book"] = LinkObject(href = f"/slots/{slot.id}/booking", method = "PUT")
    elif slot.status == AppointmentStatus.BOOKED:
        links["cancel"] = LinkObject(href = f"/slots/{slot.id}/booking", method = "DELETE")
        links["reschedule"] = LinkObject(href = f"/slots/{slot.id}", method = "PUT")
        links["join_chat"] = LinkObject(href = f"/consultations/{slot.id}/chat", method = "GET")
        
    slot.links = links
    return slot

class SlotService():
    def __init__(self):
        self._slots: dict[UUID, AppointmentSlotResponse] = {}
        
    def _has_overlap(self, doctor_id: UUID, start_time: datetime, end_time: datetime) -> bool:
        for existing in self._slots.values():
            if existing.doctor_id == doctor_id and existing.status != AppointmentStatus.CANCELLED and (existing.start_time < end_time and start_time < existing.end_time):
                return True
        return False
    
    def list_slots(self, doctor_id: UUID | None = None) -> list[AppointmentSlotResponse]:
        if doctor_id is None:
            return list(self._slots.values())
        return [slot for slot in self._slots.values() if slot.doctor_id == doctor_id]
    
    def get_slot(self, slot_id: UUID):
        return self._slots.get(slot_id)
    
    def create_slot(self, data: AppointmentSlotCreate) -> AppointmentSlotResponse:
        if self._has_overlap(data.doctor_id, start_time=data.start_time, end_time=data.end_time) is True:
            raise ProblemException(status_code=409, title="Conflict", detail="Az orvosnak már van idősávja ebben az intervallumban.", 
                                   type_uri="https://api.medconnect.local/errors/slot-conflict")
        else:
            new_slot = AppointmentSlotResponse(
                id = uuid4(),
                **data.model_dump()
            )
            slot = build_slot_links(new_slot)
            self._slots[slot.id] = new_slot
            
        return new_slot
    
    def book_slot(self, slot_id: UUID, patient_id: UUID) -> AppointmentSlotResponse:
        slot = self._slots.get(slot_id)
        if slot is None:
            raise ProblemException(status_code=404, title="Not Found", detail="A megadott idősáv nem található.")
        
        if slot.status == AppointmentStatus.BOOKED:
            if slot.patient_id == patient_id:
                return slot
            else:
                raise ProblemException(status_code=409, title="Conflict", detail="Ez az időpont már foglalt.")
        elif slot.status != AppointmentStatus.AVAILABLE:
            raise ProblemException(status_code=409, title="Conflict", detail="Törölt/Lezárt idősáv")
        else:
            slot.patient_id = patient_id
            slot.status = AppointmentStatus.BOOKED
            build_slot_links(slot)
            return slot
        
    def cancel_booking(self, slot_id: UUID) -> AppointmentSlotResponse:
        slot = self._slots.get(slot_id)
        
        if slot is None:
            raise ProblemException(status_code=404, title="Not Found", detail="Nincs mit törölni")
        
        if slot.status in {AppointmentStatus.COMPLETED, AppointmentStatus.NO_SHOW}:
            raise ProblemException(status_code=409, title="Conflict", detail="Nincs mit törölni")
        else:
            slot.patient_id = None
            slot.status = AppointmentStatus.AVAILABLE
            build_slot_links(slot)
            return slot
        
    def create_slots_batch(self, items: list[AppointmentSlotCreate]) -> list[AppointmentSlotResponse]:
        created_slots: list[AppointmentSlotResponse] = []
        
        for item in items:
            has_batch_overlap = any(
                c.doctor_id == item.doctor_id
                and c.start_time < item.end_time
                and item.start_time < c.end_time
                for c in created_slots
            )
            
            if self._has_overlap(item.doctor_id, start_time=item.start_time, end_time=item.end_time) or has_batch_overlap:
                raise ProblemException(status_code=409, title="Conflict", detail=f"Slot overlaps with an existing or batched slot for doctor {item.doctor_id}.")
            
            slot = AppointmentSlotResponse(id=uuid4(), **item.model_dump())
            created_slots.append(build_slot_links(slot))
            
        for s in created_slots:
            self._slots[s.id] = s

        return created_slots                    
                    
slot_service = SlotService()
def get_slot_service() -> SlotService: return slot_service