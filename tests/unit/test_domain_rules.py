"""`domain`만 읽고 "행이 언제 버려지나"와 "어느 profile로 도나"에 답할 수 있는가.

이 파일이 wire 스키마도 그래프도 import하지 않는 것이 요점입니다 — 규칙이 정말 안쪽에
있으면 프레임워크 없이 검증됩니다.
"""

import pytest

from heymoa_ai.domain.rules.chat import profile_key
from heymoa_ai.domain.rules.transcript import (
    BLANK_TEXT,
    NEGATIVE_OFFSET,
    REVERSED_SPAN,
    ordering_key,
    unusable_reason,
)


def test_쓸_수_있는_행은_사유가_없다() -> None:
    assert unusable_reason("배포 스크립트 고치자", 0, 1200) is None


@pytest.mark.parametrize(
    ("text", "start", "end", "reason"),
    [
        ("   ", 0, 100, BLANK_TEXT),
        ("", 0, 100, BLANK_TEXT),
        ("있음", -1, 100, NEGATIVE_OFFSET),
        ("있음", 0, -1, NEGATIVE_OFFSET),
        ("있음", 500, 100, REVERSED_SPAN),
    ],
)
def test_못_쓰는_행은_사유를_돌려준다(text: str, start: int, end: int, reason: str) -> None:
    assert unusable_reason(text, start, end) == reason


def test_사유_문구는_로그_집계_키다() -> None:
    """**문구가 바뀌면 CloudWatch 집계가 끊깁니다.** 값을 여기 못박아 둡니다."""
    assert (BLANK_TEXT, NEGATIVE_OFFSET, REVERSED_SPAN) == (
        "빈 세그먼트",
        "음수 offset",
        "시각 역전",
    )


def test_전사는_시작_시각_순으로_선다() -> None:
    rows = [(300, 400), (0, 100), (100, 200)]

    assert sorted(rows, key=lambda r: ordering_key(*r)) == [(0, 100), (100, 200), (300, 400)]


def test_시작이_같으면_끝이_이른_것이_앞이다() -> None:
    rows = [(0, 500), (0, 100)]

    assert sorted(rows, key=lambda r: ordering_key(*r)) == [(0, 100), (0, 500)]


@pytest.mark.parametrize(
    ("chat_kind", "scope", "expected"),
    [
        ("personal", "workspace", "workspace"),
        ("shared", "workspace", "workspace"),
        ("shared", "note", "meeting"),
        ("personal", "note", "note"),
    ],
)
def test_profile은_chat_kind와_scope가_함께_정한다(
    chat_kind: str, scope: str, expected: str
) -> None:
    """**`scope`만으로는 안 갈립니다** — 공유 챗봇과 노트 개인 챗봇이 둘 다 `note`로 옵니다."""
    assert profile_key(chat_kind, scope) == expected  # type: ignore[arg-type]  # 파라미터가 str입니다
