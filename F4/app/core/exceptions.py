from fastapi import Request, FastAPI
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError

from app.schemas.problem import ProblemDetails

class ProblemException(Exception):
    def __init__(self, status_code: int, title: str, detail: str, type_uri: str = "about:blank", headers: dict[str, str] | None = None) -> None:
        self.status_code = status_code
        self.title = title
        self.detail = detail
        self.type_uri = type_uri
        self.headers = headers or {}
        super().__init__(detail)
    
async def problem_exception_handler(request: Request, exc: ProblemException) -> JSONResponse:
    problem_content = ProblemDetails(type=exc.type_uri, title=exc.title, status=exc.status_code, detail=exc.detail, instance=(str(request.url.path)))
    
    return JSONResponse(content=problem_content.model_dump(exclude_none=True), media_type="application/problem+json", status_code=exc.status_code, headers=exc.headers)

async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    error_messages: list[str] = []
    for err in exc.errors():
        loc = err.get("loc", ())
        field_parts = loc[1:] if loc and loc[0] == "body" else loc
        field_path = ".".join(str(part) for part in field_parts) or "request"
        clean_msg = err.get("msg", "Invalid value").removeprefix("Value error, ")
        error_messages.append(f"{field_path}: {clean_msg}")
        
    detail_text = "; ".join(error_messages) if error_messages else "Request validation failed"
        
    problem_content = ProblemDetails(type="https://api.medconnect.local/errors/validation-error", title="Unprocessable Entity", status=422, 
                                     detail=detail_text, instance=(str(request.url.path)))
    
    return JSONResponse(content=problem_content.model_dump(exclude_none=True), status_code=422, media_type="application/problem+json")
    
def register_exception_handler(app: FastAPI) -> None:
    app.add_exception_handler(ProblemException, problem_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)