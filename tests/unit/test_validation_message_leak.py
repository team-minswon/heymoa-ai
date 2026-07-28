"""검증 실패 문구가 요청값을 되뱉지 않는지 봅니다.

이 문구는 두 곳으로 나갑니다 — 400 응답 본문이자 `errors.py`의 경고 로그입니다.
**로그는 CloudWatch에 30일 남습니다.** `callbackUrl`에 `?token=…`이 붙어 오면 그 값이
그대로 영속화되고, 한 번 새면 회수할 방법이 없습니다.

실제로 두 validator가 `{value!r}`로 URL 전문을 끼우고 있었습니다. 특히 경로 검증은
**query가 붙었다는 것 자체가 거절 사유라**, 그 분기에 닿는 URL은 query를 달고 있을
가능성이 높았습니다. codex 리뷰가 P1으로 잡았습니다.
"""

import pytest
from pydantic import ValidationError

from heymoa_ai.presentation.schemas.analyses import CreateAnalysisRequest

# 시크릿이 아니라 "로그에 나오면 안 되는 표식"입니다. S105가 이름만 보고 잡습니다.
SECRET = "s3cr3t-do-not-log"  # noqa: S105

BASE = {
    "analysisId": "01JABCDEFGHIJ",
    "noteId": "01JNOTE0000001",
    "segments": [{"speaker": "a", "text": "안녕하세요", "startMs": 0, "endMs": 10}],
}


def _message(**overrides: object) -> str:
    with pytest.raises(ValidationError) as caught:
        CreateAnalysisRequest(**{**BASE, **overrides})  # type: ignore[arg-type]
    return "; ".join(error["msg"] for error in caught.value.errors())


def test_query에_실린_값이_문구에_안_남는다() -> None:
    """**여기가 가장 위험한 자리입니다.** query가 있다는 것이 곧 거절 사유입니다."""
    message = _message(
        callbackUrl=f"http://server/internal/v1/callbacks/analyses/01JABCDEFGHIJ?token={SECRET}"
    )

    assert SECRET not in message
    assert "계약과 다르다" in message, "왜 걸렸는지는 남아야 합니다"


def test_절대주소가_아닐_때도_값이_안_남는다() -> None:
    message = _message(callbackUrl=f"not-a-url-{SECRET}")

    assert SECRET not in message


def test_자격증명이_박힌_URL도_안_남는다() -> None:
    """`user:pass@host` 형태입니다. 스킴은 맞아서 경로 검증까지 갑니다."""
    message = _message(callbackUrl=f"http://user:{SECRET}@server/wrong/path")

    assert SECRET not in message
