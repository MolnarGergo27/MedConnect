import secrets
import hashlib
import hmac
from uuid import UUID
from datetime import datetime, timezone, timedelta
from pydantic import BaseModel

from app.schemas.auth import CurrentUser, UserRole
from app.core.exceptions import ProblemException

class UserInDB(BaseModel):
    id: UUID
    email: str
    password_hash: str
    role: UserRole
    profile_id: UUID | None = None

class AuthService:
    _DUMMY_HASH = hashlib.sha256(b"medconnect-salt:dummy-password").hexdigest()

    def __init__(self) -> None:
        self._sessions: dict[str, tuple[UUID, datetime]] = {}  # key: session_id; value: (user_id, expires_at)
        self._oauth_states: set[str] = set()
        self._oauth_sessions: set[str] = set()
        self._users_by_email: dict[str, UserInDB] = {}
        self._users_by_id: dict[UUID, UserInDB] = {}

        seed_users = [
            UserInDB(
                id=UUID("11111111-1111-1111-1111-111111111111"),
                email="dr.kovacs@medconnect.local",
                password_hash=self._hash_password("Doctor123!"),
                role=UserRole.DOCTOR,
                profile_id=UUID("11111111-1111-1111-1111-111111111111"),
            ),
            UserInDB(
                id=UUID("22222222-2222-2222-2222-222222222222"),
                email="paci1@medconnect.local",
                password_hash=self._hash_password("Patient123!"),
                role=UserRole.PATIENT,
                profile_id=UUID("22222222-2222-2222-2222-222222222222"),
            ),
            UserInDB(
                id=UUID("33333333-3333-3333-3333-333333333333"),
                email="paci2@medconnect.local",
                password_hash=self._hash_password("Patient123!"),
                role=UserRole.PATIENT,
                profile_id=UUID("33333333-3333-3333-3333-333333333333"),
            ),
        ]

        for user in seed_users:
            self._users_by_email[user.email.lower()] = user
            self._users_by_id[user.id] = user

    @staticmethod
    def _hash_password(password: str) -> str:
        return hashlib.sha256(f"medconnect-salt:{password}".encode()).hexdigest()

    def authenticate_session(self, email: str, password: str) -> tuple[str, CurrentUser]:
        user = self._users_by_email.get(email.strip().lower())
        incoming_hash = self._hash_password(password)
        stored_hash = user.password_hash if user else self._DUMMY_HASH
        if user is None or not hmac.compare_digest(stored_hash, incoming_hash):
            raise ProblemException(
                status_code=401,
                title="Unauthorized",
                detail="Invalid email or password.",
            )

        session_id = secrets.token_urlsafe(32)
        expires_at = datetime.now(timezone.utc) + timedelta(minutes=60)
        self._sessions[session_id] = (user.id, expires_at)

        current_user = CurrentUser(
            id=user.id,
            email=user.email,
            role=user.role,
            profile_id=user.profile_id,
            auth_method="session",
        )

        return session_id, current_user

    def get_user_by_session(self, session_id: str) -> CurrentUser:
        session_data = self._sessions.get(session_id)
        if session_data is None:
            raise ProblemException(status_code=401, title="Unauthorized", detail="Invalid or missing session.")

        user_id, expires_at = session_data
        if expires_at <= datetime.now(timezone.utc):
            self._sessions.pop(session_id, None)
            self._oauth_sessions.discard(session_id)
            raise ProblemException(status_code=401, title="Unauthorized", detail="Session has expired.")

        user = self._users_by_id.get(user_id)
        if user is None:
            raise ProblemException(status_code=401, title="Unauthorized", detail="User not found for session.")

        auth_method = "oauth2" if session_id in self._oauth_sessions else "session"

        return CurrentUser(
            id=user.id,
            email=user.email,
            role=user.role,
            profile_id=user.profile_id,
            auth_method=auth_method,
        )

    def revoke_session(self, session_id: str) -> None:
        self._sessions.pop(session_id, None)
        self._oauth_sessions.discard(session_id)

    def create_oauth_login_url(self, redirect_uri: str) -> tuple[str, str]:
        state = secrets.token_urlsafe(24)
        self._oauth_states.add(state)

        return (
            f"https://idp.medconnect.local/authorize?client_id=medconnect-web&response_type=code&redirect_uri={redirect_uri}&state={state}",
            state,
        )

    def exchange_oauth_code(self, code: str, state: str) -> tuple[str, CurrentUser]:
        if state not in self._oauth_states:
            raise ProblemException(status_code=400, title="Bad Request", detail="Invalid or expired OAuth state.")

        self._oauth_states.remove(state)

        if code == "valid-patient-code":
            user_email = "paci1@medconnect.local"
        elif code == "valid-doctor-code":
            user_email = "dr.kovacs@medconnect.local"
        else:
            raise ProblemException(status_code=401, title="Unauthorized", detail="Invalid OAuth authorization code.")

        user = self._users_by_email.get(user_email)
        if user is None:
            raise ProblemException(status_code=401, title="Unauthorized", detail="OAuth user not found.")

        session_id = secrets.token_urlsafe(32)
        expires_at = datetime.now(timezone.utc) + timedelta(minutes=60)
        self._sessions[session_id] = (user.id, expires_at)
        self._oauth_sessions.add(session_id)

        current_user = CurrentUser(
            id=user.id,
            email=user.email,
            role=user.role,
            profile_id=user.profile_id,
            auth_method="oauth2",
        )

        return session_id, current_user

    def authenticate_basic(self, username: str, password: str) -> CurrentUser:
        if hmac.compare_digest(username, "admin") and hmac.compare_digest(password, "medconnect-admin-2026"):
            return CurrentUser(
                id=UUID("00000000-0000-0000-0000-000000000000"),
                email="admin@medconnect.local",
                role=UserRole.ADMIN,
                profile_id=None,
                auth_method="basic",
            )
        raise ProblemException(status_code=401, title="Unauthorized", detail="Invalid Basic authentication credentials.")

    def anonymize_user(self, user_id: UUID) -> None:
        user = self._users_by_id.get(user_id)
        if user is not None:
            self._users_by_email.pop(user.email.lower(), None)

            anonymized_email = f"deleted-{user_id}@anonymized.local"
            anonymized_user = user.model_copy(
                update={
                    "email": anonymized_email,
                    "password_hash": "",
                }
            )

            self._users_by_id[user_id] = anonymized_user
            self._users_by_email[anonymized_email] = anonymized_user

        sessions_to_revoke = [sid for sid, (uid, _) in self._sessions.items() if uid == user_id]
        for sid in sessions_to_revoke:
            self.revoke_session(sid)

auth_service = AuthService()
def get_auth_service() -> AuthService:
    return auth_service