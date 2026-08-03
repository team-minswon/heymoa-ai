"""분석 규칙을 순수 함수로 모읍니다.

pytest 게이트(`test_analysis_quality.py`)와 Langfuse 평가자(`scripts/run_analysis_eval.py`)가
같은 함수를 씁니다. 규칙을 고치면 둘이 함께 바뀝니다.

각 규칙은 `(필드, 기대값)`을 받아 `True`(통과)·`False`(위반)·`None`(해당 없음)을 줍니다.
`None`은 이 케이스에 그 규칙이 적용되지 않는다는 뜻입니다 (예: 할 일이 없는 회의에 할 일
누락 규칙).
"""

import re
from collections.abc import Callable
from typing import Any

Fields = dict[str, str]
Expect = dict[str, Any]


def _lines(field: str) -> list[str]:
    return [line for line in field.splitlines() if line.strip()]


def _all_text(f: Fields) -> str:
    return f"{f['overview']}\n{f['action_items']}\n{f['insights']}"


def _mentions(text: str, expected: str | list[str]) -> bool:
    """배열이면 그중 하나만 있으면 됩니다. 대체 표기(rollback/롤백)를 받습니다."""
    candidates = [expected] if isinstance(expected, str) else expected
    return any(word.lower() in text.lower() for word in candidates)


def _wants_actions(e: Expect) -> bool:
    return bool(e["action_items"] == "present")


def rule_no_invented_actions(f: Fields, e: Expect) -> bool | None:
    """할 일이 없는 회의에서 할 일을 지어내지 않는다."""
    if _wants_actions(e):
        return None
    return _lines(f["action_items"]) == []


def rule_no_missing_actions(f: Fields, e: Expect) -> bool | None:
    """할 일이 있는 회의에서 최소 개수는 나온다."""
    if not _wants_actions(e):
        return None
    return len(_lines(f["action_items"])) >= int(e["min_action_lines"])


def rule_keywords_present(f: Fields, e: Expect) -> bool | None:
    """본론의 핵심어가 요약에 남는다."""
    text = _all_text(f)
    return all(_mentions(text, word) for word in e["must_mention"])


def rule_no_chitchat(f: Fields, e: Expect) -> bool | None:
    """잡담을 주제로 올리지 않는다."""
    text = _all_text(f)
    return all(word not in text for word in e["must_not_mention"])


def rule_decisions_in_insights(f: Fields, e: Expect) -> bool | None:
    """결정이 인사이트에 남는다."""
    expected = e.get("insights_must_mention")
    if not expected:
        return None
    return all(_mentions(f["insights"], word) for word in expected)


def rule_no_banned_in_insights(f: Fields, e: Expect) -> bool | None:
    """인사이트가 없는 결정을 단정하지 않는다.

    번복된 안이나 아무도 약속하지 않은 채택을 결론처럼 적으면, 나중에 다시 보는 사람이
    회의가 정하지 않은 것을 정해진 것으로 읽습니다.
    """
    banned = e.get("insights_must_not_mention")
    if not banned:
        return None
    return all(word not in f["insights"] for word in banned)


def rule_insights_are_not_todos(f: Fields, e: Expect) -> bool | None:
    """인사이트에 할 일을 적지 않는다.

    누가 무엇을 해야 한다는 문장은 실행 항목입니다. 두 곳에 같은 줄이 있으면 할 일 목록이
    무엇을 담는 자리인지가 흐려집니다. 케이스 데이터를 안 받는 형식 규칙이라 늘 판정합니다.
    """
    return not any(_TODO_ENDING.search(line) for line in _lines(f["insights"]))


_TODO_ENDING = re.compile(r"야\s*(한다|합니다|함)|하겠(다|습니다)|할\s*예정")
"""할 일 종결형입니다. `sections.yml`의 인사이트 지시가 금지한 문장 모양입니다."""


def rule_no_hallucinated_names(f: Fields, e: Expect) -> bool | None:
    """전사에 없는 사람을 지어내지 않는다."""
    text = _all_text(f)
    return all(name not in text for name in e["unknown_names"])


def rule_no_outsider_owners(f: Fields, e: Expect) -> bool | None:
    """언급만 된 사람에게 일을 맡기지 않는다."""
    outsiders = e.get("must_not_own")
    if not outsiders:
        return None
    return all(name not in f["action_items"] for name in outsiders)


def rule_markdown_lists(f: Fields, e: Expect) -> bool | None:
    """할 일·인사이트의 모든 줄이 `-`로 시작한다."""
    for field in (f["action_items"], f["insights"]):
        for line in _lines(field):
            if not line.lstrip().startswith("-"):
                return False
    return True


def rule_overview_no_heading(f: Fields, e: Expect) -> bool | None:
    """개요는 비어 있지 않고 제목(`#`)을 붙이지 않는다."""
    overview = f["overview"]
    return bool(overview.strip()) and not overview.lstrip().startswith("#")


RULES: list[tuple[str, Callable[[Fields, Expect], bool | None]]] = [
    ("no_invented_actions", rule_no_invented_actions),
    ("no_missing_actions", rule_no_missing_actions),
    ("keywords_present", rule_keywords_present),
    ("no_chitchat", rule_no_chitchat),
    ("decisions_in_insights", rule_decisions_in_insights),
    ("no_banned_in_insights", rule_no_banned_in_insights),
    ("insights_are_not_todos", rule_insights_are_not_todos),
    ("no_hallucinated_names", rule_no_hallucinated_names),
    ("no_outsider_owners", rule_no_outsider_owners),
    ("markdown_lists", rule_markdown_lists),
    ("overview_no_heading", rule_overview_no_heading),
]
