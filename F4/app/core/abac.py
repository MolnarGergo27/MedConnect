from uuid import UUID
from datetime import datetime, timezone

from app.schemas.auth import CurrentUser, UserRole
from app.schemas.record import MedicalRecordCreate
from app.schemas.slot import AppointmentSlotResponse, AppointmentStatus
from app.core.exceptions import ProblemException

def authorize_record_read(user: CurrentUser, target_patient_id: UUID | None, slots: list[AppointmentSlotResponse]) -> UUID | None:
    if user.role == UserRole.ADMIN:
        return target_patient_id
    elif user.role == UserRole.PATIENT:
        if target_patient_id is not None and target_patient_id != user.profile_id:
            raise ProblemException(status_code=403, title="Forbidden", detail="Patients can only access their own medical records.")
        return user.profile_id
    else:
        if target_patient_id is None:
            raise ProblemException(status_code=403, title="Forbidden", detail="Doctors must specify a patient_id to query medical records.")
        
        if not any(s.doctor_id == user.profile_id and s.patient_id == target_patient_id and s.status == AppointmentStatus.BOOKED for s in slots):
            raise ProblemException(status_code=403, title="Forbidden", detail="No active treatment relationship with this patient.")
        else:
            return target_patient_id
    
def authorize_record_create(user: CurrentUser, payload: MedicalRecordCreate, slot: AppointmentSlotResponse | None, now: datetime | None = None) -> None:
    if user.role != UserRole.DOCTOR:
        raise ProblemException(status_code=403, title="Forbidden", detail="Only doctors can create clinical medical records.")
    
    if user.profile_id != payload.doctor_id:
        raise ProblemException(status_code=403, title="Forbidden", detail="Doctors can only create records under their own profile.")
    
    if slot is None or slot.status != AppointmentStatus.BOOKED or slot.doctor_id != payload.doctor_id or slot.patient_id != payload.patient_id:
        raise ProblemException(status_code=403, title="Forbidden", detail="A valid booked appointment slot between this doctor and patient is required.")
    
    current_time = now or datetime.now(timezone.utc) 
    if not (7 <= current_time.hour < 20):
        raise ProblemException(status_code=403, title="Forbidden", detail="Medical records can only be created during active clinic hours (07:00-20:00 UTC)")