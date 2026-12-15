"""One error shape for every failure, with the request id (docs/TRD.md section 4).

Error messages never repeat request text: a validation error names the field, not its value.
"""

import logging
import uuid
from collections.abc import Awaitable, Callable, Mapping

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException

log = logging.getLogger("citegate")

REQUEST_ID_HEADER = "X-Request-ID"


class Attempt(BaseModel):
    provider: str
    model: str
    outcome: str  # the kind of failure, never provider or prompt text


class ErrorDetail(BaseModel):
    message: str
    type: str
    code: str
    request_id: str
    attempts: list[Attempt] | None = None


class ErrorBody(BaseModel):
    error: ErrorDetail


class GatewayError(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        attempts: list[Attempt] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.attempts = attempts
        self.headers = headers


def _type(status: int) -> str:
    return "invalid_request_error" if status < 500 else "server_error"


def error_response(
    request: Request,
    status: int,
    code: str,
    message: str,
    attempts: list[Attempt] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    detail = ErrorDetail(
        message=message,
        type=_type(status),
        code=code,
        request_id=request.state.request_id,
        attempts=attempts,
    )
    body = ErrorBody(error=detail).model_dump(exclude_none=True)
    return JSONResponse(body, status_code=status, headers=headers)


def install(app: FastAPI) -> None:
    @app.middleware("http")
    async def request_id(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request.state.request_id = f"req_{uuid.uuid4().hex}"
        try:
            response = await call_next(request)
        except Exception as exc:  # anything unhandled still gets the one error shape
            log.error("unhandled %s on %s", type(exc).__name__, request.url.path)
            response = error_response(request, 500, "internal_error", "Internal error.")
        response.headers[REQUEST_ID_HEADER] = request.state.request_id
        return response

    @app.exception_handler(GatewayError)
    async def gateway_error(request: Request, exc: GatewayError) -> JSONResponse:
        return error_response(request, exc.status, exc.code, exc.message, exc.attempts, exc.headers)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        code = "not_found" if exc.status_code == 404 else f"http_{exc.status_code}"
        return error_response(request, exc.status_code, code, str(exc.detail), headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
        fields = sorted({".".join(str(p) for p in e["loc"]) for e in exc.errors()})
        return error_response(
            request, 400, "invalid_request", "Invalid request: " + ", ".join(fields) + "."
        )
