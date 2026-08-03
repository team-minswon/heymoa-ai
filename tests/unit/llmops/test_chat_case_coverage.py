"""여섯 자리 전부에 케이스가 있는가. 모델을 안 부르고 정책과 케이스만 대조합니다.

프로필 해석은 순수 함수라 유료 계층에 올릴 이유가 없습니다. 배선 자체는
`tests/integration/test_chat_stream.py`가 가짜 모델로 이미 봅니다.
"""

from typing import Any

import pytest

from heymoa.infrastructure.config.policies import load_chat_policy
from tests.evaluation.chatbot.harness import case_turn
from tests.evaluation.chatbot.loading import CHAT_CASES, ChatCase, build_case

POLICY = load_chat_policy()
PLACES = frozenset(POLICY.profiles) | frozenset(POLICY.providers)


def _covered(cases: tuple[ChatCase, ...]) -> frozenset[str]:
    """케이스들이 실제로 도는 자리입니다. 프로필은 정책이 고르고 provider는 연동이 정합니다."""
    profiles = {POLICY.select(case_turn(case, "무엇이 정해졌나요?")).key for case in cases}
    return frozenset(profiles) | {name for case in cases for name in case.integrations}


def _uncovered(want: frozenset[str], cases: tuple[ChatCase, ...]) -> list[str]:
    return sorted(want - _covered(cases))


def test_공유_노트_대화는_meeting으로_해석된다() -> None:
    case = build_case(_raw("공유 케이스", profile="note", kind="shared"))

    assert POLICY.select(case_turn(case, "무엇이 정해졌나요?")).key == "meeting"


def test_kind를_안_적은_케이스는_지금과_똑같이_돈다() -> None:
    """이미 올라간 Langfuse 아이템에는 `kind`가 없습니다. 그것이 그대로 읽혀야 합니다."""
    case = build_case(_raw("옛 케이스", profile="note"))

    assert POLICY.select(case_turn(case, "무엇이 정해졌나요?")).key == "note"


def test_여섯_자리에_케이스가_하나씩은_있다() -> None:
    assert _uncovered(PLACES, CHAT_CASES) == []


def test_자리를_늘리고_케이스를_안_만들면_그_이름을_댄다() -> None:
    """0건인 자리가 조용히 초록이면 프롬프트를 고쳐도 아무것도 안 잡힙니다."""
    assert _uncovered(PLACES | {"slack"}, CHAT_CASES) == ["slack"]


@pytest.mark.parametrize("case", CHAT_CASES, ids=[case.name for case in CHAT_CASES])
def test_케이스가_적은_연동은_실재하는_provider다(case: ChatCase) -> None:
    """오타를 적으면 그 자리는 영영 0건인데 커버리지 검사는 초록이 됩니다."""
    assert not set(case.integrations) - set(POLICY.providers)


def _raw(name: str, **extra: str) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "name": name,
        "why": "커버리지 검증",
        "turns": [{"user": "무엇이 정해졌나요?", "expect": {}}],
    }
    return raw | extra
