from fastapi import Request, Depends
from fastapi.security import HTTPBasicCredentials, HTTPBasic

from app.schemas.auth import CurrentUser
from app.services.auth_service import get_auth_service, AuthService
from app.core.exceptions import ProblemException

SESSION_COOKIE_NAME = "medconnect_session"

def get_current_user(request: Request, service: AuthService = Depends(get_auth_service)) -> CurrentUser:
    session_id = request.cookies.get(SESSION_COOKIE_NAME)
    
    if not session_id:
        raise ProblemException(status_code=401, title="Unauthorized", detail="Authentication required.")
    return service.get_user_by_session(session_id)

def require_basic_admin(credentials: HTTPBasicCredentials = Depends(HTTPBasic(auto_error=False)), service: AuthService = Depends(get_auth_service)) -> CurrentUser:
    if credentials is None:
        raise ProblemException(
            status_code=401, 
            title="Unauthorized", 
            detail="Basic authentication credentials required.", headers = {"WWW-Authenticate": 'Basic realm="MedConnect Admin"'}
        )
    return service.authenticate_basic(credentials.username, credentials.password)