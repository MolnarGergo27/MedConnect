from uuid import UUID
from fastapi import Request, Depends, Response, APIRouter

from app.core.security import SESSION_COOKIE_NAME, AuthService, get_auth_service, get_current_user, require_basic_admin
from app.core.rate_limit import rate_limit
from app.schemas.auth import LoginRequest, CurrentUser, OAuthCallbackResponse
from app.services.record_service import record_service
from app.services.auth_service import auth_service
from app.services.audit_service import audit_producer

def _set_session_cookie(response: Response, session_id: str) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session_id,
        httponly=True,
        secure=False,
        samesite="lax",
        max_age=3600,
        path="/"
    )
    
router = APIRouter(tags=["Auth & Admin"])

@router.post('/auth/login', dependencies = [Depends(rate_limit("auth_login", max_requests=5, window_seconds=60))])
def login(payload: LoginRequest, response: Response, service: AuthService = Depends(get_auth_service)) -> CurrentUser:
    session_id, current_user = service.authenticate_session(payload.email, payload.password)
    _set_session_cookie(response, session_id)
    
    return current_user

@router.post('/auth/logout')
def logout(request: Request, response: Response, service: AuthService = Depends(get_auth_service)):
    session_id = request.cookies.get(SESSION_COOKIE_NAME)
    if session_id:
        service.revoke_session(session_id)
        
    response.delete_cookie(SESSION_COOKIE_NAME, path="/")
    return {"message": "Logged out"}
    
@router.get('/auth/me')
def get_auth(current_user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    return current_user

@router.get('/auth/oauth/login')
def get_oauth_login(redirect_uri: str = "http://localhost:8000/auth/oauth/callback", service: AuthService = Depends(get_auth_service)):
    url, state = service.create_oauth_login_url(redirect_uri)
    return {"authorization_url": url, "state": state}
    
@router.get('/auth/oauth/callback')
def callback(code: str, state: str, response: Response, service: AuthService = Depends(get_auth_service)) -> OAuthCallbackResponse:
    session_id, current_user = service.exchange_oauth_code(code, state)
    _set_session_cookie(response, session_id)
    
    return OAuthCallbackResponse(message="OAuth login succesful", user=current_user)
    
@router.get('/admin/system-status')
def system_status(admin: CurrentUser = Depends(require_basic_admin)):
    return {"status": "healthy", "authenticated_as": admin.email, "auth_method": admin.auth_method}

@router.delete('/admin/patients/{patient_id}/gdpr-forget')
def gdpr_forget(patient_id: UUID, admin: CurrentUser = Depends(require_basic_admin)):
    count = record_service.anonymize_patient_records(patient_id)
    auth_service.anonymize_user(patient_id)
    
    return {"status": "anonymized", "patient_id": str(patient_id), "anonymized_records_count": count}

@router.get('/admin/audit-events')
def audit_events(admin: CurrentUser = Depends(require_basic_admin), resource_type: str | None = None):
    return audit_producer.replay_events(resource_type)