"""철회 판정이 여섯 갈래를 가르고 다수결이 나쁜 쪽으로 기우는지 봅니다. 모델은 없습니다."""

from tsidpy import TSID

from heymoa.application.dto.live import (
    Change,
    ClassificationResult,
    Dropped,
    ModelInput,
    Proposal,
)
from heymoa.domain.value_objects.change import DropReason, Operation
from heymoa.domain.value_objects.proposal import ProposalKind
from tests.evaluation.live_context.retraction.dataset import Case
from tests.evaluation.live_context.retraction.judge import (
    CaseSummary,
    Verdict,
    majority,
    observe,
)

POSITIVE = Case("S1", 10, "RETRACT", links_to=4, ambiguous=False)
NEGATIVE = Case("S1", 12, "DISSENT", links_to=4, ambiguous=False)


def _proposal(created_sequence: int) -> Proposal:
    return Proposal(
        TSID(created_sequence),
        1,
        ProposalKind.DECISION,
        "결정",
        False,
        created_sequence,
        created_sequence,
    )


def _result(
    changes: tuple[Change, ...] = (), drops: tuple[Dropped, ...] = ()
) -> ClassificationResult:
    return ClassificationResult(
        ModelInput((), (), ()),
        changes,
        drops,
        len(changes) + len(drops),
        len(changes),
        False,
        False,
        "m",
        "p",
        "t",
        "s",
    )


def _retract(target: Proposal) -> Change:
    return Change(0, Operation.RETRACT, target, None, None, ())


def test_라벨이_가리킨_대상을_닫으면_적중이다() -> None:
    shown = (_proposal(4),)

    assert observe(POSITIVE, _result((_retract(shown[0]),)), shown).verdict is Verdict.HIT


def test_다른_명제를_닫으면_오표적이다() -> None:
    shown = (_proposal(4), _proposal(7))

    assert observe(POSITIVE, _result((_retract(shown[1]),)), shown).verdict is Verdict.WRONG_TARGET


def test_대상이_선별에_있는데_안_닫으면_미발생이다() -> None:
    assert observe(POSITIVE, _result(), (_proposal(4),)).verdict is Verdict.MISS


def test_대상이_선별에_없으면_대상_없음이다() -> None:
    assert observe(POSITIVE, _result(), (_proposal(7),)).verdict is Verdict.NO_TARGET


def test_음성에_RETRACT가_나면_남발이다() -> None:
    shown = (_proposal(4),)

    assert observe(NEGATIVE, _result((_retract(shown[0]),)), shown).verdict is Verdict.OVERUSE


def test_결과가_없으면_표를_안_던진다() -> None:
    assert observe(POSITIVE, None, ()).verdict is Verdict.NO_VOTE


def test_역할_때문에_버려진_CLOSE를_따로_센다() -> None:
    dropped = Dropped(0, DropReason.INVALID_EVIDENCE_ROLE, {"mode": "CLOSE", "target": 1}, 1)

    observation = observe(POSITIVE, _result(drops=(dropped,)), (_proposal(4),))

    assert (observation.emitted_close, observation.dropped_close, observation.verdict) == (
        1,
        1,
        Verdict.MISS,
    )


def test_다수결은_결과_없는_회차를_빼고_센다() -> None:
    assert majority([Verdict.NO_VOTE, Verdict.HIT, Verdict.HIT, Verdict.MISS]) is Verdict.HIT


def test_동점이면_나쁜_쪽을_고른다() -> None:
    assert majority([Verdict.HIT, Verdict.MISS]) is Verdict.MISS


def test_회차마다_갈린_케이스는_뒤집힘으로_남는다() -> None:
    summary = CaseSummary(POSITIVE, Verdict.HIT, (Verdict.HIT, Verdict.MISS, Verdict.HIT))

    assert summary.flipped is True
