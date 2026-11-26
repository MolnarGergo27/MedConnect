from pydantic import BaseModel
from uuid import UUID
from enum import StrEnum

class UserRole(StrEnum):
    PATIENT = "patient"
    DOCTOR = "doctor"
    ADMIN = "admin"    
    
class LoginRequest(BaseModel):
    email: str
    password: str
    
class CurrentUser(BaseModel):
    id: UUID
    email: str
    role: UserRole
    profile_id: UUID | None = None
    auth_method: str # session, oauth2, basic
    
class OAuthCallbackResponse(BaseModel):
    message: str
    user: CurrentUser