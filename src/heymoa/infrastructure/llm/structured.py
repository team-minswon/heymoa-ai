"""구조화 출력(`with_structured_output(..., include_raw=True)`) 응답을 읽습니다."""

from typing import Any

from langchain_core.exceptions import OutputParserException

from heymoa.infrastructure.llm.failures import check_blocked_output

__all__ = ["read_structured"]


def read_structured(response: Any) -> object:
    """거절 · 미완료 · 파싱 실패를 걸러 모델이 낸 값(`parsed`)을 돌려줍니다. 스키마 검증은 부르는 쪽이 합니다.

    Raises:
        GatewayStreamStoppedError: 모델이 거절했습니다. 재시도해도 같은 답이라 파싱 실패와 가릅니다.
        OutputParserException: 봉투가 아니거나 응답이 끝까지 안 왔습니다.
        Exception: `parsing_error` 를 그대로 올립니다. 스트림 중 API 오류(402 잔액 소진 등)도 여기 실려
            와서, 감싸면 실패 갈래를 잃습니다. 파싱 실패는 `ValueError` 계열입니다.
    """
    if not isinstance(response, dict):
        raise OutputParserException(f"구조화 출력 봉투가 아닙니다: {type(response).__name__}")
    raw = response.get("raw")
    check_blocked_output(raw)
    if isinstance(error := response.get("parsing_error"), Exception):
        raise error
    metadata = getattr(raw, "response_metadata", None) or {}
    if metadata.get("model_provider") == "openai" and metadata.get("status") != "completed":
        raise OutputParserException("모델 응답이 끝까지 도착하지 않았습니다")
    return response.get("parsed")
