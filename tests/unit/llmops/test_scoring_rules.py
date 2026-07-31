"""규칙은 LLM 없이 합성 필드로 검증된다."""

from tests.evaluation.analysis_rules import RULES, rule_no_invented_actions

_RULE_NAMES = {name for name, _ in RULES}


def _fields(
    overview: str = "개요.", action_items: str = "- 할 일", insights: str = "- 인사이트"
) -> dict[str, str]:
    return {"overview": overview, "action_items": action_items, "insights": insights}


def test_규칙이_아홉개다() -> None:
    assert len(RULES) == 9


def test_할_일이_없어야_하는데_있으면_위반() -> None:
    expect = {"action_items": "empty"}
    assert rule_no_invented_actions(_fields(action_items="- 지어낸 일"), expect) is False


def test_할_일이_있어야_하면_해당없음() -> None:
    expect = {"action_items": "present"}
    assert rule_no_invented_actions(_fields(), expect) is None
