"""규칙은 LLM 없이 합성 필드로 검증된다."""

import json

from heymoa.domain.entities.analysis import AnalysisResult
from heymoa.domain.entities.transcript import Transcript, TranscriptSegment
from tests.evaluation.analysis.loading import CASE_DIR
from tests.evaluation.analysis.rules import (
    RULES,
    Fields,
    Item,
    fields_of,
    rule_decisions_are_not_todos,
    rule_decisions_present,
    rule_evidence_coverage,
    rule_evidence_in_range,
    rule_evidence_supports_item,
    rule_no_banned_in_decisions,
    rule_no_invented_actions,
    rule_no_list_markers,
)

GROUNDED = "01JSEG0000000"
"""합성 필드가 쓰는 유일한 세그먼트입니다. 근거 규칙의 범위 안이 이 하나입니다."""


def _item(content: str, *evidence: str) -> Item:
    return {"content": content, "evidence": list(evidence)}



def _fields(
    overview: tuple[str, ...] = ("개요.",),
    action_items: tuple[str, ...] = ("할 일",),
    decisions: tuple[str, ...] = ("정해진 것",),
) -> Fields:
    """전부 근거가 붙은 항목입니다. 근거를 보는 규칙은 자기 필드를 직접 만듭니다.

    유일한 세그먼트가 모든 항목 본문을 담고 있어서, 근거가 항목을 받쳐 준다고 봅니다.
    """
    return {
        "sections": {
            "overview": [_item(content, GROUNDED) for content in overview],
            "action_items": [_item(content, GROUNDED) for content in action_items],
            "decisions": [_item(content, GROUNDED) for content in decisions],
        },
        "segment_ids": [GROUNDED],
        "segments": {GROUNDED: " ".join(overview + action_items + decisions)},
    }


def _expects() -> list[dict[str, object]]:
    return [
        json.loads(path.read_text(encoding="utf-8"))["expect"]
        for path in sorted(CASE_DIR.glob("*.json"))
    ]


def test_규칙이_열네개다() -> None:
    assert len(RULES) == 14


def test_할_일이_없어야_하는데_있으면_위반() -> None:
    expect = {"action_items": "empty"}
    assert rule_no_invented_actions(_fields(action_items=("지어낸 일",)), expect) is False


def test_할_일이_있어야_하면_해당없음() -> None:
    expect = {"action_items": "present"}
    assert rule_no_invented_actions(_fields(), expect) is None


def test_결정에_할_일_종결형이_있으면_위반() -> None:
    fields = _fields(decisions=("민수: 배포 스크립트를 수정해야 한다",))

    assert rule_decisions_are_not_todos(fields, {}) is False


def test_종결형_규칙은_케이스_데이터가_없어도_판정한다() -> None:
    """형식 규칙이라 해당 없음을 안 냅니다. 케이스가 안 적어도 늘 걸립니다."""
    assert rule_decisions_are_not_todos(_fields(), {}) is True


def test_결과_서술형_결정은_통과한다() -> None:
    """지시가 가르치는 문형입니다. 결정과 기준을 남겨도 할 일로 안 읽혀야 합니다."""
    fields = _fields(decisions=("결제 실패율이 4%를 넘으면 롤백한다는 기준을 정했다",))

    assert rule_decisions_are_not_todos(fields, {}) is True


def test_결과_서술형이_결정_규칙도_같이_만족한다() -> None:
    """할 일 규칙을 통과시키려다 결정 규칙을 깨면 안 됩니다."""
    fields = _fields(decisions=("Redis 캐시가 없으면 검색 P95가 1초를 넘는다",))
    expect = {"decisions_must_mention": ["Redis"]}

    assert rule_decisions_present(fields, expect) is True


def test_당위가_문장_중간에_있어도_위반() -> None:
    """종결형만 바꾸는 회피를 막습니다. 판정이 줄 어디에서든 걸립니다."""
    fields = _fields(decisions=("롤백 기준을 정해야 한다고 서연이 확인한다",))

    assert rule_decisions_are_not_todos(fields, {}) is False


def test_결정이_비면_통과한다() -> None:
    """남길 것이 없으면 아무것도 안 내는 것이 정상 결과입니다."""
    assert rule_decisions_are_not_todos(_fields(decisions=()), {}) is True


def test_의지형_문장은_위반() -> None:
    fields = _fields(decisions=("지원이 금요일까지 롤백 스크립트를 정리하겠습니다",))

    assert rule_decisions_are_not_todos(fields, {}) is False


def test_결정에_금지어가_있으면_위반() -> None:
    expect = {"decisions_must_not_mention": ["연간 전용으로 결정"]}
    fields = _fields(decisions=("연간 전용으로 결정했다",))

    assert rule_no_banned_in_decisions(fields, expect) is False


def test_금지어를_안_적은_케이스는_해당없음() -> None:
    assert rule_no_banned_in_decisions(_fields(), {}) is None


def test_금지어_규칙이_실제_케이스에_걸린다() -> None:
    """케이스에 안 채우면 전 케이스가 해당 없음이라 재는 것이 안 늡니다."""
    filled = [e for e in _expects() if rule_no_banned_in_decisions(_fields(), e) is not None]

    assert len(filled) >= 2


def test_종결형_규칙이_실제_케이스_전부를_판정한다() -> None:
    """형식 규칙이라 한 건도 해당 없음이 없어야 합니다. 하나라도 비면 그 케이스는 안 재집니다."""
    expects = _expects()
    judged = [e for e in expects if rule_decisions_are_not_todos(_fields(), e) is not None]

    assert len(judged) == len(expects)


def test_실제_케이스가_여섯건이다() -> None:
    """위 두 검사가 세는 모수입니다. 케이스가 줄면 여기가 먼저 빨개집니다."""
    assert len(_expects()) == 6


def test_목록_기호로_시작하는_본문은_위반() -> None:
    """구조화 출력이 모양을 맡아도 본문 문자열 안까지는 못 막습니다."""
    assert rule_no_list_markers(_fields(action_items=("- 배포 스크립트 수정",)), {}) is False


def test_평범한_본문은_목록_규칙을_통과한다() -> None:
    assert rule_no_list_markers(_fields(), {}) is True


def test_전사에_없는_세그먼트를_가리키면_위반() -> None:
    """**ai가 이미 버리므로 0이어야 합니다.** 남아 있으면 되돌리는 표가 갈린 것입니다."""
    fields = _fields()
    fields["sections"]["overview"] = [_item("개요.", "01JSEGNOTHERE")]

    assert rule_evidence_in_range(fields, {}) is False


def test_전부_전사_안을_가리키면_통과한다() -> None:
    assert rule_evidence_in_range(_fields(), {}) is True


def test_근거_없는_항목도_범위_규칙은_통과한다() -> None:
    """근거 0개는 버리지 않기로 한 항목입니다. 범위 규칙이 그것을 위반으로 세면 안 됩니다."""
    fields = _fields()
    fields["sections"]["overview"] = [_item("개요.")]

    assert rule_evidence_in_range(fields, {}) is True


def test_근거_0개가_문턱을_넘으면_위반() -> None:
    fields = _fields()
    fields["sections"] = {
        "overview": [_item("개요.")],
        "action_items": [_item("할 일")],
        "decisions": [_item("정해진 것", GROUNDED)],
    }

    assert rule_evidence_coverage(fields, {}) is False


def test_근거가_다_붙으면_통과한다() -> None:
    assert rule_evidence_coverage(_fields(), {}) is True


def test_항목이_하나도_없으면_해당없음() -> None:
    """뽑을 것이 없던 회의입니다. 비율을 낼 모수가 없습니다."""
    fields = _fields(overview=(), action_items=(), decisions=())

    assert rule_evidence_coverage(fields, {}) is None


def test_근거가_항목_내용을_받쳐주면_통과한다() -> None:
    assert rule_evidence_supports_item(_fields(), {}) is True


def test_근거를_엉뚱한_줄로_바꾸면_위반() -> None:
    """줄 번호가 전부 전사 안이라 범위 규칙은 초록입니다. 근거가 맞는지는 여기만 봅니다."""
    fields = _fields()
    fields["segments"] = {GROUNDED: "점심 뭐 먹을지 얘기했다"}

    assert rule_evidence_supports_item(fields, {}) is False


def test_핵심어_하나만_겹쳐도_통과한다() -> None:
    """한국어 조사 때문에 토큰이 그대로는 잘 안 맞습니다. 엄격하게 보면 늘 빨개집니다."""
    fields = _fields(overview=("배포 스크립트를 고치기로 했다",), action_items=(), decisions=())
    fields["segments"] = {GROUNDED: "그 배포 절차가 문제였어요"}

    assert rule_evidence_supports_item(fields, {}) is True


def test_근거가_전부_비면_해당없음() -> None:
    """근거 0개는 `evidence_coverage`가 볼 몫입니다."""
    fields = _fields()
    fields["sections"] = {"overview": [_item("개요.")], "action_items": [], "decisions": []}

    assert rule_evidence_supports_item(fields, {}) is None


ELSEWHERE = "01JSEG0000001"
"""항목과 아무 낱말도 안 겹치는 두 번째 세그먼트입니다."""


def _mixed(total: int, missed: int) -> Fields:
    """`missed`개만 엉뚱한 줄을 가리키는 항목 `total`개입니다."""
    return {
        "sections": {
            "overview": [
                _item(f"결제 실패율 이야기 {n}", ELSEWHERE if n < missed else GROUNDED)
                for n in range(total)
            ],
            "action_items": [],
            "decisions": [],
        },
        "segment_ids": [GROUNDED, ELSEWHERE],
        "segments": {GROUNDED: "결제 실패율이 올랐어요", ELSEWHERE: "점심 뭐 먹죠"},
    }


def test_어긋난_비율이_문턱_이하면_통과한다() -> None:
    """넷 중 하나(0.25)입니다. 조사 때문에 한둘은 늘 안 맞아서, 여기서 빨개지면 규칙이
    항상 빨갛습니다."""
    assert rule_evidence_supports_item(_mixed(4, 1), {}) is True


def test_어긋난_비율이_문턱을_넘으면_위반() -> None:
    """셋 중 하나(0.33)입니다. 문턱을 올려 초록을 만들면 골든셋이 근거를 안 재게 됩니다."""
    assert rule_evidence_supports_item(_mixed(3, 1), {}) is False


def test_본문이_없는_세그먼트를_가리키면_위반() -> None:
    """`fields_of`가 싣지 않은 id를 근거로 대면 받쳐 주는 것이 없습니다. 조용히 통과시키면
    본문을 안 싣는 회귀가 이 규칙을 통째로 무력화합니다."""
    fields = _fields()
    fields["segments"] = {}

    assert rule_evidence_supports_item(fields, {}) is False


def test_대조할_낱말이_없는_항목은_판정에서_뺀다() -> None:
    """한 글자짜리 응답은 어느 줄에나 있습니다. 세면 아무 근거나 통과시킵니다."""
    fields = _fields()
    fields["sections"] = {"overview": [_item("네.", GROUNDED)], "action_items": [], "decisions": []}

    assert rule_evidence_supports_item(fields, {}) is None


def _transcript(*segments: TranscriptSegment) -> Transcript:
    return Transcript(segments=segments)


def test_채점_입력이_세그먼트_본문을_싣는다() -> None:
    """본문이 없으면 `evidence_supports_item`이 모든 항목을 어긋난 것으로 셉니다."""
    transcript = _transcript(
        TranscriptSegment(segment_id="01JSEGA", text="결제 실패율이 올랐어요", start_ms=0, end_ms=1)
    )

    assert fields_of(AnalysisResult(sections={}), transcript)["segments"] == {
        "01JSEGA": "결제 실패율이 올랐어요"
    }


def test_못_쓰는_세그먼트는_채점_입력에서_빠진다() -> None:
    """모델이 본 전사에도 없는 줄입니다. 여기 남으면 범위 규칙이 없는 줄을 초록으로 봅니다."""
    transcript = _transcript(
        TranscriptSegment(segment_id="01JSEGA", text="본문", start_ms=0, end_ms=1),
        TranscriptSegment(segment_id="01JSEGB", text="   ", start_ms=2, end_ms=3),
    )

    assert "01JSEGB" not in fields_of(AnalysisResult(sections={}), transcript)["segments"]
