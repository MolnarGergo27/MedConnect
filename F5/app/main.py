from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.logging_filter import configure_secure_logging
from app.core.exceptions import register_exception_handler
from app.core.versioning import MediaTypeVersionMiddleware
from app.api.v1.slots import router as slots_router
from app.api.v1.doctors import router as doctors_router
from app.api.v1.records import router as records_router
from app.api.v1.lab_orders import router as lab_orders_router
from app.api.v1.auth import router as auth_router
from app.api.v1.consultations import router as consultation_router
from app.api.v1.soap_bridge import router as soap_router

configure_secure_logging()

app = FastAPI(title="Medconnect API", version="1.0.0")

register_exception_handler(app)
app.add_middleware(CORSMiddleware, allow_origins=["https://app.medconnect.local", "http://localhost:3000"],
                   allow_credentials=True, allow_methods=["GET", "POST", "PUT", "DELETE"], allow_headers=["Accept", "Content-Type", "Authorization"])

app.add_middleware(MediaTypeVersionMiddleware)
app.include_router(slots_router)
app.include_router(doctors_router)
app.include_router(records_router)
app.include_router(lab_orders_router)
app.include_router(auth_router)
app.include_router(consultation_router)
app.include_router(soap_router)