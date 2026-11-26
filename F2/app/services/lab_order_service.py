from uuid import UUID, uuid4

from app.schemas.lab_order import LabOrderCreate, LabOrderResponse, LabOrderStatus

class LabOrderService():
    def __init__(self):
        self._orders: dict[UUID, LabOrderResponse] = {}
        
    def create_order(self, data: LabOrderCreate) -> LabOrderResponse:
        new_order = LabOrderResponse(
            id = uuid4(),
            status=LabOrderStatus.ORDERED,
            **data.model_dump()
        )
        self._orders[new_order.id] = new_order
        
        return new_order
    
    def list_orders(self, patient_id: UUID | None = None) -> list[LabOrderResponse]:
        if patient_id is None:
            return list(self._orders.values())
        else:
            return [ord for ord in self._orders.values() if ord.patient_id == patient_id]
        
lab_order_service = LabOrderService()
def get_lab_order_service() -> LabOrderService: return lab_order_service