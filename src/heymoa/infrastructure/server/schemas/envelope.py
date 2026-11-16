"""heymoa-server 응답 봉투 `{success, data, error}` 입니다.

실시간 lane 은 모르는 필드를 거부합니다(`extra="forbid"`). 서버가 뜻을 바꾼 것을 우리만
모르는 채 넘기면 색인이 서버와 갈라지기 때문이고, 관대하게 읽는 `base.ServerBody` 와
그래서 갈라져 있습니다.
"""

from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

__all__ = ["AppErrorResponse", "StrictServerBody", "SuccessResponse", "error_code"]


class StrictServerBody(BaseModel):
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
    """실패 봉투의 `error.code` 만 꺼냅니다. 봉투 모양이 아니면 None 입니다. 본문은 로그에 싣지 않습니다."""
    try:
        payload = response.json()
    except ValueError:
        return None
    error = payload.get("error") if isinstance(payload, dict) else None
    code = error.get("code") if isinstance(error, dict) else None
    return code if isinstance(code, str) else None
