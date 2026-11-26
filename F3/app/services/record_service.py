import xml.etree.ElementTree as ET
from csv import DictWriter
from io import StringIO
from uuid import UUID, uuid4
from datetime import datetime, timezone

from app.schemas.record import MedicalRecordResponse, MedicalRecordCreate

class RecordService():
    def __init__(self):
        self._records: dict[UUID, MedicalRecordResponse]  =  {}
        
    def create_record(self, data: MedicalRecordCreate) -> MedicalRecordResponse:
        new_record  =  MedicalRecordResponse(
            id  =  uuid4(),
            patient_id  =  data.patient_id,
            doctor_id = data.doctor_id,
            slot_id = data.slot_id,
            diagnosis_code = data.diagnosis_code,
            clinical_notes = data.clinical_notes,
            created_at = datetime.now(timezone.utc)
        )
        self._records[new_record.id] = new_record
        
        return new_record
    
    def list_records(self, patient_id: UUID | None = None) -> list[MedicalRecordResponse]:
        if patient_id is None:
            return list(self._records.values())
        else:
            return [rec for rec in self._records.values() if rec.patient_id == patient_id]
        
    def anonymize_patient_records(self, patient_id: UUID) -> int:
        anonymized_uuid = UUID("00000000-0000-0000-0000-000000000000")
        count = 0

        for record_id, rec in self._records.items():
            if rec.patient_id == patient_id:
                self._records[record_id] = rec.model_copy(
                    update={
                        "patient_id": anonymized_uuid,
                        "clinical_notes": "[ANONYMIZED UNDER GDPR ART. 17]",
                        "diagnosis_code": "ANON",
                    }
                )
                count += 1

        return count
        
def records_to_csv(records: list[MedicalRecordResponse]) -> str:
    buffer = StringIO()
    field_names = list(MedicalRecordResponse.model_fields.keys())
    writer = DictWriter(buffer, fieldnames=field_names)
    writer.writeheader()
    
    for record in records:
        writer.writerow(record.model_dump(mode="json"))
        
    return buffer.getvalue()

def records_to_xml(records: list[MedicalRecordResponse]) -> str:
    root = ET.Element("medical_records")
    for record in records:
        record_el = ET.SubElement(root, "record")
        for key, val in record.model_dump(mode="json").items():
            child = ET.SubElement(record_el, key)
            child.text = "" if val is None else str(val)
        
    return ET.tostring(root, encoding="unicode", xml_declaration=True)
        
record_service = RecordService()
def get_record_service() -> RecordService: return record_service