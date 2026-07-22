"""에러 응답의 wire 포맷. 계약의 ErrorResponse와 필드가 같아야 합니다."""

from pydantic import BaseModel

__all__ = ["ErrorResponse"]


class ErrorResponse(BaseModel):
    code: str
    message: str
