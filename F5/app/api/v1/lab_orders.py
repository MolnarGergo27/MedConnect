from fastapi import APIRouter, Depends, status, Response
from uuid import UUID
from typing import Any

from app.schemas.lab_order import LabOrderResponse, LabOrderCreate, LabOrderStatusResponse, LabOrderStatus, LabOrderCompleteRequest
from app.services.lab_order_service import get_lab_order_service, LabOrderService

router = APIRouter(prefix = "/lab-orders", tags=["Lab Orders"])

@router.post('', status_code=status.HTTP_201_CREATED)
def create_orders(payload: LabOrderCreate, response: Response, service: LabOrderService = Depends(get_lab_order_service)) -> LabOrderResponse:
    response.headers["Cache-Control"] = "no-store"
    return service.create_order(payload)

@router.get('', status_code=status.HTTP_200_OK)
def get_orders(response: Response, patient_id: UUID | None = None, service: LabOrderService = Depends(get_lab_order_service)) -> list[LabOrderResponse]:
    response.headers["Cache-Control"] = "no-store"
    return service.list_orders(patient_id)

@router.get('/{order_id}/status')
def get_order_status(order_id: UUID, response: Response, service: LabOrderService = Depends(get_lab_order_service)) -> LabOrderStatusResponse:
    response.headers["Cache-Control"] = "no-store"
    status_data = service.get_order_status(order_id)
    
    if status_data.status in (LabOrderStatus.PENDING, LabOrderStatus.PROCESSING, LabOrderStatus.ORDERED):
        response.headers["Retry-After"] = "2"
        
    return status_data

@router.post('/{order_id}/complete')
async def complete_order(order_id: UUID, payload: LabOrderCompleteRequest, response: Response, service: LabOrderService = Depends(get_lab_order_service)) -> dict[str, Any]:
    response.headers["Cache-Control"] =  "no-store"
    return await service.complete_order(order_id=order_id, result_summary=payload.result_summary)