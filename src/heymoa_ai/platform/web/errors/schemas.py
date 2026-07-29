"""에러 응답의 wire 포맷. 계약의 ErrorResponse와 필드가 같아야 합니다."""

from pydantic import BaseModel, Field

__all__ = ["ErrorResponse"]


class ErrorResponse(BaseModel):
    """400 본문입니다. FastAPI 기본 422 detail 배열 대신 이걸 내보냅니다."""

    code: str = Field(description="기계 판독용 에러 코드 (예: INVALID_REQUEST)")
    message: str = Field(description="사람이 읽는 설명. 어느 필드가 왜 걸렸는지 한 줄로 담습니다")
