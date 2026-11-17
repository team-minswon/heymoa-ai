"""heymoa-server 응답 봉투 `{success, data, error}` 를 담습니다."""

from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

__all__ = ["AppErrorResponse", "StrictServerBody", "SuccessResponse", "error_code"]


class StrictServerBody(BaseModel):
    """모르는 필드를 거부하는 wire 바탕 모델입니다."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        extra="forbid",
        strict=True,
    )


class SuccessResponse[B: BaseModel](StrictServerBody):
    success: Literal[True]
    data: B
    error: None


class AppErrorDetail(StrictServerBody):
    field: str
    message: str


class AppError(StrictServerBody):
    code: str
    message: str
    details: tuple[AppErrorDetail, ...] | None


class AppErrorResponse(StrictServerBody):
    success: Literal[False]
    data: None
    error: AppError


def error_code(response: httpx.Response) -> str | None:
    """실패 봉투에서 `error.code` 만 꺼냅니다.

    Returns:
        봉투 모양이 아니면 None 입니다.
    """
    try:
        payload = response.json()
    except ValueError:
        return None
    error = payload.get("error") if isinstance(payload, dict) else None
    code = error.get("code") if isinstance(error, dict) else None
    return code if isinstance(code, str) else None
