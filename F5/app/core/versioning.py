from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from app.schemas.problem import ProblemDetails

VENDOR_MEDIA_TYPE = "application/vnd.med.v1+json"
SUPPORTED_ACCEPT_TYPES = {"*/*", "application/json", VENDOR_MEDIA_TYPE}
EXCLUDED_PATHS = {"/docs", "/redoc", "/openapi.json"}
RECORD_EXPORT_TYPES = {"text/csv", "application/xml", "text/xml"}

class MediaTypeVersionMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.url.path in EXCLUDED_PATHS or request.url.path.startswith("/soap"):
            return await call_next(request)

        is_records_get = (request.method == "GET" and request.url.path.startswith("/records"))
        allowed_types = (SUPPORTED_ACCEPT_TYPES | RECORD_EXPORT_TYPES if is_records_get else SUPPORTED_ACCEPT_TYPES)

        accept_header = request.headers.get("accept", "")
        accepted_types: set[str] = set()

        if accept_header:
            accepted_types = {
                item.split(";")[0].strip().lower()
                for item in accept_header.split(",")
                if item.strip()
            }
            if accepted_types and not (accepted_types & allowed_types):
                problem = ProblemDetails(type="https://api.medconnect.local/errors/not-acceptable", title="Not Acceptable", status=406, 
                                         detail=(f"Unsupported Accept header: '{accept_header}'. "f"Supported media types: {', '.join(sorted(allowed_types))}"), 
                                         instance=str(request.url.path))
                return JSONResponse(status_code=406, content=problem.model_dump(exclude_none=True), media_type="application/problem+json")

        response = await call_next(request)

        is_explicit_export = bool(accepted_types & RECORD_EXPORT_TYPES) and not bool(accepted_types & SUPPORTED_ACCEPT_TYPES)
        if response.status_code < 400 and not is_explicit_export:
            response.headers["content-type"] = VENDOR_MEDIA_TYPE

        return response