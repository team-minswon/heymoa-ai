"""에러 응답의 wire 포맷. 계약의 `ErrorResponse`와 필드가 같아야 합니다."""

from pydantic import Field

from heymoa.presentation.schemas.base import Wire

__all__ = ["ErrorResponse"]


class ErrorResponse(Wire):
    """400과 404 본문입니다. FastAPI 기본 `detail` 배열 대신 이것을 내보냅니다."""

    code: str = Field(description="기계 판독용 에러 코드 (예: INVALID_REQUEST)")
    message: str = Field(description="사람이 읽는 설명")
