"""철회 판정이 여섯 갈래를 가르고 다수결이 나쁜 쪽으로 기우는지 봅니다. 모델은 없습니다."""

from tsidpy import TSID

from heymoa.application.dto.live import (
    ChangeDto,
    ClassificationResultDto,
    DroppedDto,
    LiveSnapshotDto,
    ModelInputDto,
    ProposalDto,
)
from heymoa.application.dto.live import UtteranceDto as SpokenLine
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.domain.value_objects.live_batching import BatchGate
from heymoa.domain.value_objects.proposals.change import DropReason, Operation
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from tests.evaluation.live_context.retraction.dataset import Case
from tests.evaluation.live_context.retraction.judge import (
    CaseSummary,
    Summary,
    Verdict,
    majority,
    observe,
    summarize,
)
from tests.replay.session import Cycle, ReplayReport

POSITIVE = Case("S1", 10, "RETRACT", links_to=4, ambiguous=False)
NEGATIVE = Case("S1", 12, "DISSENT", links_to=4, ambiguous=False)


def _proposal(created_sequence: int) -> ProposalDto:
    return ProposalDto(
        TSID(created_sequence),
        1,
        ProposalKind.DECISION,
        "결정",
        False,
        created_sequence,
        created_sequence,
    )


def _result(
    changes: tuple[ChangeDto, ...] = (), drops: tuple[DroppedDto, ...] = ()
) -> ClassificationResultDto:
    return ClassificationResultDto(
        ModelInputDto((), (), ()),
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


def _retract(target: ProposalDto) -> ChangeDto:
    return ChangeDto(0, Operation.RETRACT, target, None, None, ())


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
    dropped = DroppedDto(0, DropReason.INVALID_EVIDENCE_ROLE, {"mode": "CLOSE", "target": 1}, 1)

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


def test_대상을_맞춘_RETRACT가_섞여_있으면_적중이다() -> None:
    """맞춘 것 하나면 적중입니다. 같은 주기에 난 엉뚱한 RETRACT 는 이 케이스에서 안 보입니다."""
    shown = (_proposal(4), _proposal(7))

    assert (
        observe(POSITIVE, _result((_retract(shown[1]), _retract(shown[0]))), shown).verdict
        is Verdict.HIT
    )


def test_대상이_없는_RETRACT는_오표적이다() -> None:
    """`target` 이 `None` 인 RETRACT 는 문법상 CREATE 뿐이라 나올 수 없지만, 적중으로 세지 않습니다."""
    change = ChangeDto(0, Operation.RETRACT, None, None, None, ())

    assert observe(POSITIVE, _result((change,)), (_proposal(4),)).verdict is Verdict.WRONG_TARGET


def test_역할이_아닌_사유로_버려진_CLOSE는_낸_것에만_든다() -> None:
    dropped = DroppedDto(0, DropReason.CLOSED_TARGET, {"mode": "CLOSE"}, 1)

    observation = observe(POSITIVE, _result(drops=(dropped,)), (_proposal(4),))

    assert (observation.emitted_close, observation.dropped_close) == (1, 0)


def test_raw가_dict가_아닌_drop은_CLOSE로_세지_않는다() -> None:
    """스키마부터 깨진 출력은 `mode` 를 읽을 자리가 없습니다. 낸 CLOSE 에서 빠집니다."""
    dropped = DroppedDto(0, DropReason.SCHEMA_INVALID, "CLOSE", None)

    assert observe(POSITIVE, _result(drops=(dropped,)), (_proposal(4),)).emitted_close == 0


def test_표가_하나도_없으면_판정을_안_한다() -> None:
    assert majority([Verdict.NO_VOTE, Verdict.NO_VOTE]) is Verdict.NO_VOTE


def test_세_판정이_동점이면_가장_나쁜_것을_고른다() -> None:
    assert majority([Verdict.HIT, Verdict.MISS, Verdict.OVERUSE]) is Verdict.OVERUSE


NOTE = parse_tsid("0K9GVJT2C4Q2A")


def _cycle(
    from_sequence: int,
    to_sequence: int,
    result: ClassificationResultDto | None,
    shown: tuple[ProposalDto, ...] = (),
) -> Cycle:
    batch = tuple(
        SpokenLine(NOTE, sequence, "말", None) for sequence in range(from_sequence, to_sequence + 1)
    )
    snapshot = LiveSnapshotDto(
        NOTE, False, to_sequence, None, from_sequence, to_sequence, None, (), batch, shown
    )
    return Cycle(0, BatchGate.TIME, from_sequence, to_sequence, 1, len(shown), snapshot, result)


def _report(*cycles: Cycle) -> ReplayReport:
    return ReplayReport(NOTE, len(cycles), list(cycles))


def test_케이스의_세션이_회차에_없으면_표를_못_던진다() -> None:
    summary = summarize([POSITIVE], {})

    assert summary.cases[0].verdict is Verdict.NO_VOTE


def test_회차마다_갈린_판정은_다수결로_접힌다() -> None:
    shown = (_proposal(4),)
    hit = _report(_cycle(10, 10, _result((_retract(shown[0]),)), shown))
    miss = _report(_cycle(10, 10, _result(), shown))

    summary = summarize([POSITIVE], {"S1": [miss, hit, hit]})

    assert summary.cases[0].verdict is Verdict.HIT


def test_회차_수는_가장_많이_돈_세션을_따른다() -> None:
    one = _report(_cycle(10, 10, _result()))

    assert summarize([], {"S1": [one], "S2": [one, one]}).rounds == 2


def test_케이스를_덮는_첫_주기로_판정한다() -> None:
    """seq 하나가 두 주기에 겹치면 앞 주기가 이깁니다. 발화 하나가 주기 하나라는 가정입니다."""
    shown = (_proposal(4),)
    report = _report(
        _cycle(8, 10, _result((_retract(shown[0]),)), shown), _cycle(10, 12, _result(), shown)
    )

    assert summarize([POSITIVE], {"S1": [report]}).cases[0].verdict is Verdict.HIT


def test_버려진_CLOSE는_회차마다_더해진다() -> None:
    dropped = DroppedDto(0, DropReason.INVALID_EVIDENCE_ROLE, {"mode": "CLOSE"}, 1)
    report = _report(_cycle(10, 10, _result(drops=(dropped,)), (_proposal(4),)))

    assert summarize([POSITIVE], {"S1": [report, report]}).dropped_close == 2


def _summary(*verdicts: Verdict) -> Summary:
    cases = tuple(
        CaseSummary(POSITIVE if verdict is not Verdict.OVERUSE else NEGATIVE, verdict, (verdict,))
        for verdict in verdicts
    )
    return Summary(cases, 1, 0, 0)


def test_대상_없음은_미발생률의_분모에서_빠진다() -> None:
    """앞 주기가 대상을 안 만든 것은 이 이슈의 미발생이 아닙니다."""
    assert _summary(Verdict.HIT, Verdict.MISS, Verdict.NO_TARGET).miss_rate == 0.5


def test_판정할_양성이_없으면_미발생률이_없다() -> None:
    """0.0 으로 내면 아무것도 못 잰 회차가 만점으로 보입니다."""
    assert _summary(Verdict.NO_TARGET).miss_rate is None


def test_오표적도_남발로_센다() -> None:
    assert (
        _summary(Verdict.OVERUSE, Verdict.WRONG_TARGET, Verdict.HIT, Verdict.CLEAN).overuse_rate
        == 0.5
    )


def test_결과_없는_표는_요약에_따로_센다() -> None:
    summary = Summary(
        (CaseSummary(POSITIVE, Verdict.HIT, (Verdict.NO_VOTE, Verdict.HIT, Verdict.NO_VOTE)),),
        rounds=3,
        emitted_close=0,
        dropped_close=0,
    )

    assert summary.no_votes == 2


def test_회차가_없으면_완결이_아니다() -> None:
    summary = Summary(
        (CaseSummary(POSITIVE, Verdict.NO_VOTE, ()),), rounds=0, emitted_close=0, dropped_close=0
    )

    assert summary.complete is False


def test_표가_회차보다_적은_케이스는_완결을_막는다() -> None:
    summary = Summary(
        (CaseSummary(POSITIVE, Verdict.HIT, (Verdict.HIT,)),),
        rounds=2,
        emitted_close=0,
        dropped_close=0,
    )

    assert summary.complete is False


def test_라벨_밖_주기의_실패도_완결을_막는다() -> None:
    """라벨이 있는 세션은 멀쩡하고 라벨 없는 세션의 주기 하나가 결과 없이 끝난 회차입니다."""
    shown = (_proposal(4),)
    labeled = _report(_cycle(10, 10, _result((_retract(shown[0]),)), shown))
    unlabeled = _report(_cycle(1, 2, None))

    summary = summarize([POSITIVE], {"S1": [labeled], "S2": [unlabeled]})

    assert (summary.failed_cycles, summary.complete) == (1, False)
