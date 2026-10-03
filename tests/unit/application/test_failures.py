"""실패를 계약이 정한 코드로 옮기는 표.

**이 표를 읽는 곳이 둘입니다.** 채팅은 SSE의 `error` 이벤트로, 분석은 callback 본문으로
내보냅니다. 그래서 표가 웹 계층이 아니라 여기 있고, 두 경로가 같은 코드를 씁니다.
"""

import pytest

from heymoa.application.policies.failures import (
    CONTEXT_UNAVAILABLE,
    INTERNAL,
    LLM_PROVIDER_ERROR,
    NOT_FOUND,
    SERVICE_RESTARTING,
    TIMEOUT,
    code_of,
)
from heymoa.domain.exceptions import (
    AnalysisFailedError,
    AnalysisTimeoutError,
    ApprovalNotFoundError,
    ContextUnavailableError,
    DomainError,
    ServiceRestartingError,
)


@pytest.mark.parametrize(
    ("exc", "code"),
    [
        (AnalysisTimeoutError(), TIMEOUT),
        (AnalysisFailedError(), LLM_PROVIDER_ERROR),
        (ContextUnavailableError(), CONTEXT_UNAVAILABLE),
        (ApprovalNotFoundError(), NOT_FOUND),
        (ServiceRestartingError(), SERVICE_RESTARTING),
    ],
)
def test_아는_실패는_그_코드로_나간다(exc: DomainError, code: str) -> None:
    assert code_of(exc) == code


def test_타임아웃이_분석_실패보다_먼저_걸린다() -> None:
    """**타임아웃은 분석 실패의 하위 클래스입니다.** 순서가 뒤집히면 둘이 같은 코드로 나가고,
    server는 재시도해도 되는 것과 안 되는 것을 구분할 근거를 잃습니다."""
    assert code_of(AnalysisTimeoutError()) != code_of(AnalysisFailedError())


def test_모르는_실패는_우리_쪽_문제다() -> None:
    """모델 장애와 뭉뚱그리면 server 로그에 "AI가 죽었다"로 남아서 코드를 나눈 의미가 없어집니다."""
    assert code_of(ValueError("계산이 틀렸습니다")) == INTERNAL


def test_취소도_우리_쪽_문제로_분류한다() -> None:
    """`BaseException`을 받는 이유입니다. `Exception`만 받으면 여기서 다시 터집니다."""
    assert code_of(KeyboardInterrupt()) == INTERNAL
