from fastapi import APIRouter, Depends, status, Response
from uuid import UUID

from app.schemas.lab_order import LabOrderResponse, LabOrderCreate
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