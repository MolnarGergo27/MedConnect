from uuid import UUID, uuid4
from fastapi import status
from typing import Any
from datetime import datetime, timezone

from app.schemas.lab_order import LabOrderCreate, LabOrderResponse, LabOrderStatus, LabOrderStatusResponse, LabOrderCompleteRequest
from app.core.exceptions import ProblemException
from app.services.notification_service import notification_dispatcher

class LabOrderService():
    def __init__(self):
        self._orders: dict[UUID, LabOrderResponse] = {}
        self._results: dict[UUID, str] = {}
        
    def create_order(self, data: LabOrderCreate) -> LabOrderResponse:
        new_order = LabOrderResponse(
            id = uuid4(),
            status=LabOrderStatus.ORDERED,
            ordered_at=datetime.now(timezone.utc),
            **data.model_dump()
        )
        self._orders[new_order.id] = new_order
        
        return new_order
    
    def list_orders(self, patient_id: UUID | None = None) -> list[LabOrderResponse]:
        if patient_id is None:
            return list(self._orders.values())
        else:
            return [ord for ord in self._orders.values() if ord.patient_id == patient_id]
        
    def get_order_status(self, order_id: UUID) -> LabOrderStatusResponse:
        order = self._orders.get(order_id)
        if order is None:
            raise ProblemException(status_code=status.HTTP_404_NOT_FOUND, title="Not Found", detail=f"Lab order {order_id} not found")
        
        if order.status in (LabOrderStatus.ORDERED, LabOrderStatus.PENDING):
            order.status = LabOrderStatus.PROCESSING
            
        is_in_progress = order.status in (LabOrderStatus.ORDERED, LabOrderStatus.PENDING, LabOrderStatus.PROCESSING)
        
        return LabOrderStatusResponse(order_id=order.id, status=order.status, poll_after_seconds=2 if is_in_progress else 0, result_summary=self._results.get(order.id))
    
    async def complete_order(self, order_id: UUID, result_summary: str, sender_fn: Any = None) -> dict[str, Any]:
        order = self._orders.get(order_id)
        
        if order is None:
            raise ProblemException(status_code=status.HTTP_404_NOT_FOUND, title="Not Found", detail=f"Lab order {order_id} not found.")
        
        order.status = LabOrderStatus.COMPLETED
        order.result_summary = result_summary
        self._results[order.id] = result_summary
        
        async def default_sender(recipient_id: UUID, message: str) -> bool:
            return True
        
        notification_result = await notification_dispatcher.send_with_retry(recipient_id=order.patient_id, message=f"Your lab result ({order_id}) is ready: {result_summary}", sender_fn=sender_fn or default_sender)
        
        return {
            "order_id": order.id,
            "status": order.status,
            "result_summary": order.result_summary,
            "notification": notification_result
        }
              
lab_order_service = LabOrderService()
def get_lab_order_service() -> LabOrderService: return lab_order_service