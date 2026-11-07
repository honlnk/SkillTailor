"""统一错误信封与 API 错误。"""

from __future__ import annotations

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.infrastructure.logging import get_logger

logger = get_logger(__name__)


class AppError(Exception):
    """业务错误基类：带稳定错误码，可安全返回给客户端。"""

    status_code = 400
    code = "app_error"

    def __init__(self, message: str, *, detail: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"


class PermissionDeniedError(AppError):
    status_code = 403
    code = "permission_denied"


class UnauthorizedError(AppError):
    status_code = 401
    code = "unauthorized"


class ValidationAppError(AppError):
    status_code = 422
    code = "validation_failed"


class ConflictError(AppError):
    status_code = 409
    code = "conflict"


def error_body(code: str, message: str, detail: str | None = None,
               request_id: str | None = None, issues: list | None = None) -> dict:
    error: dict[str, object] = {"code": code, "message": message}
    if detail:
        error["detail"] = detail
    # F5/问题 8：程序校验失败的结构化问题数组（code/node_id/config_path/
    # reason/fix_hint）随信封透传，页面与模型工具复用同一结构。
    if issues:
        error["issues"] = issues
    if request_id:
        error["request_id"] = request_id
    return {"error": error}


def register_exception_handlers(app) -> None:
    """统一错误信封：所有非 2xx 响应都是 {"error": {...}}。"""

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError):
        return JSONResponse(
            status_code=exc.status_code,
            content=error_body(exc.code, exc.message, exc.detail,
                               getattr(request.state, "request_id", None),
                               issues=getattr(exc, "issues", None)),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation(request: Request, exc: RequestValidationError):
        first = exc.errors()[0] if exc.errors() else {}
        location = ".".join(str(p) for p in first.get("loc", []))
        return JSONResponse(
            status_code=422,
            content=error_body(
                "validation_failed",
                first.get("msg", "请求参数不正确"),
                location or None,
                getattr(request.state, "request_id", None),
            ),
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http(request: Request, exc: StarletteHTTPException):
        return JSONResponse(
            status_code=exc.status_code,
            content=error_body(f"http_{exc.status_code}", str(exc.detail), request_id=getattr(request.state, "request_id", None)),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected(request: Request, exc: Exception):
        logger.error("unhandled_exception", path=request.url.path, error=repr(exc))
        return JSONResponse(
            status_code=500,
            content=error_body("internal_error", "服务内部错误", request_id=getattr(request.state, "request_id", None)),
        )
