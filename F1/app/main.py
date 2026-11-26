from fastapi import FastAPI

from app.core.exceptions import register_exception_handler
from app.core.versioning import MediaTypeVersionMiddleware
from app.api.v1.slots import router as slots_router
from app.api.v1.doctors import router as doctors_router
from app.api.v1.records import router as records_router
from app.api.v1.lab_orders import router as lab_orders_router

app = FastAPI(title="Medconnect API", version="1.0.0")

register_exception_handler(app)
app.add_middleware(MediaTypeVersionMiddleware)
app.include_router(slots_router)
app.include_router(doctors_router)
app.include_router(records_router)
app.include_router(lab_orders_router)