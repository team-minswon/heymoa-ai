"""규칙은 LLM 없이 합성 필드로 검증된다."""

import json

from tests.evaluation.analysis.loading import CASE_DIR
from tests.evaluation.analysis.rules import (
    RULES,
    rule_decisions_in_insights,
    rule_insights_are_not_todos,
    rule_no_banned_in_insights,
    rule_no_invented_actions,
)

_RULE_NAMES = {name for name, _ in RULES}


def _fields(
    overview: str = "개요.", action_items: str = "- 할 일", insights: str = "- 인사이트"
) -> dict[str, str]:
    return {"overview": overview, "action_items": action_items, "insights": insights}


def _expects() -> list[dict[str, object]]:
    return [
        json.loads(path.read_text(encoding="utf-8"))["expect"]
        for path in sorted(CASE_DIR.glob("*.json"))
    ]


def test_규칙이_열한개다() -> None:
    assert len(RULES) == 11


def test_할_일이_없어야_하는데_있으면_위반() -> None:
    expect = {"action_items": "empty"}
    assert rule_no_invented_actions(_fields(action_items="- 지어낸 일"), expect) is False


def test_할_일이_있어야_하면_해당없음() -> None:
    expect = {"action_items": "present"}
    assert rule_no_invented_actions(_fields(), expect) is None


def test_인사이트에_할_일_종결형이_있으면_위반() -> None:
    fields = _fields(insights="- 민수: 배포 스크립트를 수정해야 한다")

    assert rule_insights_are_not_todos(fields, {}) is False


def test_종결형_규칙은_케이스_데이터가_없어도_판정한다() -> None:
    """형식 규칙이라 해당 없음을 안 냅니다. 케이스가 안 적어도 늘 걸립니다."""
    assert rule_insights_are_not_todos(_fields(), {}) is True


def test_결과_서술형_인사이트는_통과한다() -> None:
    """지시가 가르치는 문형입니다. 결정과 기준을 남겨도 할 일로 안 읽혀야 합니다."""
    fields = _fields(insights="- 결제 실패율이 4%를 넘으면 롤백한다는 기준을 정했다")

    assert rule_insights_are_not_todos(fields, {}) is True


def test_결과_서술형이_결정_규칙도_같이_만족한다() -> None:
    """할 일 규칙을 초록으로 만들면서 결정 규칙을 깨면 안 됩니다."""
    fields = _fields(insights="- Redis 캐시가 없으면 검색 P95가 1초를 넘는다")
    expect = {"insights_must_mention": ["Redis"]}

    assert rule_decisions_in_insights(fields, expect) is True


def test_당위가_문장_중간에_있어도_위반() -> None:
    """종결형만 바꾸는 회피를 막습니다. 판정이 줄 어디에서든 걸립니다."""
    fields = _fields(insights="- 롤백 기준을 정해야 한다고 서연이 확인한다")

    assert rule_insights_are_not_todos(fields, {}) is False


def test_인사이트가_비면_통과한다() -> None:
    """남길 것이 없으면 아무것도 안 쓰는 것이 정상 결과입니다."""
    assert rule_insights_are_not_todos(_fields(insights=""), {}) is True


def test_의지형_문장은_위반() -> None:
    fields = _fields(insights="- 지원이 금요일까지 롤백 스크립트를 정리하겠습니다")

    assert rule_insights_are_not_todos(fields, {}) is False


def test_인사이트에_금지어가_있으면_위반() -> None:
    expect = {"insights_must_not_mention": ["연간 전용으로 결정"]}
    fields = _fields(insights="- 연간 전용으로 결정했다")

    assert rule_no_banned_in_insights(fields, expect) is False


def test_금지어를_안_적은_케이스는_해당없음() -> None:
    assert rule_no_banned_in_insights(_fields(), {}) is None


def test_금지어_규칙이_실제_케이스에_걸린다() -> None:
    """케이스에 안 채우면 전 케이스가 해당 없음이라 재는 것이 안 늡니다."""
    filled = [e for e in _expects() if rule_no_banned_in_insights(_fields(), e) is not None]

    assert len(filled) >= 2


def test_종결형_규칙이_실제_케이스_전부를_판정한다() -> None:
    """형식 규칙이라 한 건도 해당 없음이 없어야 합니다. 하나라도 비면 그 케이스는 안 재집니다."""
    expects = _expects()
    judged = [e for e in expects if rule_insights_are_not_todos(_fields(), e) is not None]

    assert len(judged) == len(expects)


def test_실제_케이스가_여섯건이다() -> None:
    """위 두 검사가 세는 모수입니다. 케이스가 줄면 여기가 먼저 빨개집니다."""
    assert len(_expects()) == 6
