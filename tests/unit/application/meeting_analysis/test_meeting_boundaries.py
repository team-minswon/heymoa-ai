from dataclasses import replace

import pytest

from heymoa.application.dto.meeting_analysis.input import MeetingInput, ProposalReference
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJob
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    ContextAddition,
    EvaluationAxis,
    EvaluationObservation,
    EvaluationResult,
    MeetingRelation,
    MeetingResult,
    RegionFailure,
    RegionSuccess,
    RelationResult,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.services.meeting_references import (
    resolve_citations,
    resolve_proposal,
    validate_evaluation,
    validate_relations,
)
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind, RelationJudgment
from heymoa.domain.value_objects.proposal import CloseReason, ProposalStatus


def relation(meeting: MeetingInput, source: int = 2, target: int = 3) -> MeetingRelation:
    return MeetingRelation(
        resolve_proposal(meeting, source, 1),
        resolve_proposal(meeting, target, 1),
        MeetingRelationKind.EXECUTES,
        RelationJudgment.PROPOSED,
        "캐시 도입 결정의 후속 작업입니다.",
        resolve_citations(meeting, (1, 2)),
    )


def test_한_결정의_두_작업을_연결해도_원본과_관련_없는_명제는_남습니다(
    meeting: MeetingInput,
) -> None:
    original = meeting.proposals
    expected = RelationResult((), (relation(meeting), relation(meeting, target=7)))
    result = validate_relations(meeting, expected)
    assert (result, meeting.proposals) == (expected, original)


def test_이슈_해결_제안은_원본_상태를_닫지_않습니다(meeting: MeetingInput) -> None:
    proposed = replace(relation(meeting, target=1), kind=MeetingRelationKind.RESOLVES)
    validate_relations(meeting, RelationResult((), (proposed,)))
    assert meeting.proposals[0].status is ProposalStatus.OPEN


def test_해결된_질문을_평가_근거로_보존합니다(meeting: MeetingInput) -> None:
    evaluation = EvaluationResult(
        (
            EvaluationObservation(
                EvaluationAxis.REMAINING_QUESTIONS,
                "캐시 위치 질문은 해소되었습니다.",
                "적용 이후 결과를 확인해 주세요.",
                (resolve_proposal(meeting, 6, 1),),
                resolve_citations(meeting, (3,)),
            ),
        ),
        "전체 회의",
        "질문의 명시적 답변을 확인합니다.",
    )
    assert validate_evaluation(meeting, evaluation) == evaluation


def test_철회한_명제의_현재_관계는_빈_성공으로_버리지_않습니다(meeting: MeetingInput) -> None:
    with pytest.raises(ValueError, match="철회"):
        validate_relations(meeting, RelationResult((), (relation(meeting, source=5),)))


@pytest.mark.parametrize("number,revision", [(0, 1), (-1, 1), (8, 1), (1, 2), (1, 0)])
def test_번호와_revision_불일치를_거절합니다(
    meeting: MeetingInput, number: int, revision: int
) -> None:
    with pytest.raises(ValueError):
        resolve_proposal(meeting, number, revision)


@pytest.mark.parametrize("numbers", [(0,), (-1,), (1, 5)])
def test_없는_전사_번호를_포함하면_전체_참조_복원을_실패시킵니다(
    meeting: MeetingInput, numbers: tuple[int, ...]
) -> None:
    with pytest.raises(ValueError, match="근거 번호"):
        resolve_citations(meeting, numbers)


def test_근거_네_개를_세_개로_자르지_않습니다(meeting: MeetingInput) -> None:
    assert resolve_citations(meeting, (1, 2, 3, 4)) == tuple(item.id for item in meeting.utterances)


def test_동일_관계만_중복_제거합니다(meeting: MeetingInput) -> None:
    item = relation(meeting)
    assert validate_relations(meeting, RelationResult((), (item, item))).relations == (item,)


def test_중복_관계의_다른_판단을_숨기지_않습니다(meeting: MeetingInput) -> None:
    item = relation(meeting)
    with pytest.raises(ValueError, match="충돌"):
        validate_relations(
            meeting, RelationResult((), (item, replace(item, judgment=RelationJudgment.UNCERTAIN)))
        )


@pytest.mark.parametrize("failure", ["revision", "outside", "citation", "direction"])
def test_잘못된_관계_참조는_영역_검증을_실패시킵니다(meeting: MeetingInput, failure: str) -> None:
    item = relation(meeting)
    broken = {
        "revision": replace(item, source=replace(item.source, revision=2)),
        "outside": replace(item, source=ProposalReference(Tsid(999), 1)),
        "citation": replace(item, citations=(Tsid(999),)),
        "direction": replace(item, kind=MeetingRelationKind.BACKGROUND),
    }[failure]
    with pytest.raises(ValueError):
        validate_relations(meeting, RelationResult((), (broken,)))


def test_근거_없는_관계_제안은_거절합니다(meeting: MeetingInput) -> None:
    with pytest.raises(ValueError, match="전사 근거"):
        replace(relation(meeting), citations=())


def test_불확실_판단은_관계_없음과_구분됩니다(meeting: MeetingInput) -> None:
    item = replace(
        relation(meeting),
        judgment=RelationJudgment.UNCERTAIN,
        citations=(),
        reason="인과를 확인할 근거가 부족합니다.",
    )
    assert validate_relations(meeting, RelationResult((), (item,))).relations == (item,)


def test_맥락_설명도_없는_근거를_버리지_않습니다(meeting: MeetingInput) -> None:
    context = ContextAddition(
        resolve_proposal(meeting, 2, 1),
        "도입 배경입니다.",
        (Tsid(999),),
        RelationJudgment.PROPOSED,
    )
    with pytest.raises(ValueError, match="전사 근거"):
        validate_relations(meeting, RelationResult((context,), ()))


@pytest.mark.parametrize(
    "failure", ["duplicate", "revision", "speaker", "citation", "closed_issue"]
)
def test_깨진_원본은_접수용_입력으로_만들지_않습니다(meeting: MeetingInput, failure: str) -> None:
    with pytest.raises(ValueError):
        match failure:
            case "duplicate":
                replace(meeting, proposals=meeting.proposals + (meeting.proposals[0],))
            case "revision":
                item = replace(meeting.proposals[1], resolves=ProposalReference(Tsid(6), 2))
                replace(meeting, proposals=(meeting.proposals[0], item, *meeting.proposals[2:]))
            case "speaker":
                replace(meeting, speakers=())
            case "citation":
                replace(meeting, utterances=meeting.utterances[:1])
            case "closed_issue":
                replace(
                    meeting.proposals[0],
                    status=ProposalStatus.CLOSED,
                    close_reason=CloseReason.RESOLVED,
                )


def test_화자의_실명을_몰라도_입력은_유효합니다(meeting: MeetingInput) -> None:
    assert meeting.speakers[0].name is None


def test_평가_실패가_관계_성공을_지우지_않습니다() -> None:
    success = RegionSuccess(Tsid(400), RelationResult((), ()))
    result = MeetingResult(
        frozenset(AnalysisRegion),
        success,
        RegionFailure("MODEL_FAILED", "평가 호출에 실패했습니다."),
    )
    assert result.relations == success


def test_평가_불가와_실행_실패는_다릅니다() -> None:
    evaluation = EvaluationResult((), "빈 회의", "근거 기반 평가", "전사가 없습니다.")
    result = MeetingResult(
        frozenset({AnalysisRegion.EVALUATION}),
        None,
        RegionSuccess(Tsid(400), evaluation),
    )
    assert isinstance(result.evaluation, RegionSuccess)


@pytest.mark.parametrize(
    "requested", [frozenset(AnalysisRegion), frozenset({AnalysisRegion.EVALUATION}), frozenset()]
)
def test_요청_영역과_누락된_결과를_혼동하지_않습니다(requested: frozenset[AnalysisRegion]) -> None:
    with pytest.raises(ValueError):
        MeetingResult(requested, RegionSuccess(Tsid(400), RelationResult((), ())), None)


def test_미요청_평가의_부재는_허용합니다() -> None:
    result = MeetingResult(
        frozenset({AnalysisRegion.RELATIONS}),
        RegionSuccess(Tsid(400), RelationResult((), ())),
        None,
    )
    assert result.evaluation is None


def test_평가_관찰_누락을_정상_빈_평가로_채우지_않습니다() -> None:
    with pytest.raises(ValueError, match="평가 불가"):
        EvaluationResult((), "전체 회의", "근거 기반 평가")


def test_빈_회의의_관계_없음을_실패로_바꾸지_않습니다(meeting: MeetingInput) -> None:
    empty = replace(
        meeting,
        proposals=(),
        utterances=(),
        speakers=(),
        read=replace(meeting.read, boundary_sequence=0, applies=()),
    )
    assert validate_relations(empty, RelationResult((), ())) == RelationResult((), ())


def test_평가의_없는_명제_근거를_성공으로_버리지_않습니다(meeting: MeetingInput) -> None:
    observation = EvaluationObservation(
        EvaluationAxis.DECISION_CLARITY,
        "결정이 모호합니다.",
        "범위를 확인해 주세요.",
        (ProposalReference(Tsid(999), 1),),
        (),
    )
    with pytest.raises(ValueError, match="명제 참조"):
        validate_evaluation(
            meeting, EvaluationResult((observation,), "전체 회의", "명확성을 확인합니다.")
        )


def test_재생성은_이전_실행과_같은_식별자를_쓰지_않습니다(meeting: MeetingInput) -> None:
    with pytest.raises(ValueError, match="다른 식별자"):
        MeetingAnalysisJob(
            Tsid(500),
            Tsid(501),
            meeting,
            "ai-input-version",
            frozenset({AnalysisRegion.EVALUATION}),
            CallbackTarget("https://server.example/callback", None),
            Tsid(501),
        )
