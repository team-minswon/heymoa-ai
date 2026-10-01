from dataclasses import replace

import pytest

from heymoa.application.dto.meeting_analysis.input import MeetingInput, ProposalReference
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    ContextDraft,
    EvaluationAxis,
    EvaluationDrafts,
    EvaluationObservation,
    EvaluationResult,
    MeetingRelation,
    MeetingResult,
    ObservationDraft,
    RegionFailure,
    RegionSuccess,
    RelationDraft,
    RelationDrafts,
    RelationResult,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.meeting_references import (
    resolve_citations,
    resolve_label,
    screen_evaluation,
    screen_relations,
)
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind, RelationJudgment
from heymoa.domain.value_objects.proposal import CloseReason, ProposalStatus


def draft(
    source: str = "D1",
    target: str = "T1",
    kind: MeetingRelationKind = MeetingRelationKind.EXECUTES,
    judgment: RelationJudgment = RelationJudgment.PROPOSED,
    citations: tuple[int, ...] = (1, 2),
) -> RelationDraft:
    """fixture 의 라벨: I1 이슈, D1 결정, T1·T2·T3 할 일, D2 철회된 결정, Q1 해결된 질문."""
    return RelationDraft(
        kind, source, target, judgment, "캐시 도입 결정의 후속 작업입니다.", citations
    )


def resolved(meeting: MeetingInput, item: RelationDraft) -> MeetingRelation:
    return MeetingRelation(
        resolve_label(meeting, item.source),
        resolve_label(meeting, item.target),
        item.kind,
        item.judgment,
        item.reason,
        resolve_citations(meeting, item.citations),
    )


def screened(meeting: MeetingInput, *items: RelationDraft) -> RelationResult:
    return screen_relations(meeting, RelationDrafts((), items)).result


def test_한_결정의_두_작업을_연결해도_원본과_관련_없는_명제는_남습니다(
    meeting: MeetingInput,
) -> None:
    original = meeting.proposals
    first, second = draft(), draft(target="T3")
    result = screened(meeting, first, second)
    assert (result.relations, meeting.proposals) == (
        (resolved(meeting, first), resolved(meeting, second)),
        original,
    )


def test_이슈_해결_제안은_원본_상태를_닫지_않습니다(meeting: MeetingInput) -> None:
    screened(meeting, draft(target="I1", kind=MeetingRelationKind.RESOLVES))
    assert meeting.proposals[0].status is ProposalStatus.OPEN


def observation(proposals: tuple[str, ...] = ("Q1",)) -> ObservationDraft:
    return ObservationDraft(
        EvaluationAxis.REMAINING_QUESTIONS,
        "캐시 위치 질문은 해소되었습니다.",
        "적용 이후 결과를 확인해 주세요.",
        proposals,
        (3,),
    )


def evaluation(*observations: ObservationDraft) -> EvaluationDrafts:
    return EvaluationDrafts(observations, "전체 회의", "질문의 명시적 답변을 확인합니다.", None)


def test_해결된_질문을_평가_근거로_보존합니다(meeting: MeetingInput) -> None:
    expected = EvaluationObservation(
        EvaluationAxis.REMAINING_QUESTIONS,
        "캐시 위치 질문은 해소되었습니다.",
        "적용 이후 결과를 확인해 주세요.",
        (resolve_label(meeting, "Q1"),),
        resolve_citations(meeting, (3,)),
    )
    assert screen_evaluation(meeting, evaluation(observation())).result.observations == (expected,)


def test_평가에서_되돌리지_못한_관찰만_버리고_나머지는_남깁니다(meeting: MeetingInput) -> None:
    """관찰 하나의 라벨이 표 밖이라고 평가 영역 전체를 버리지 않습니다(APP-781)."""
    screening = screen_evaluation(meeting, evaluation(observation(("D99",)), observation()))
    assert (len(screening.result.observations), len(screening.dropped)) == (1, 1)


def test_철회한_명제를_끝점으로_쓴_관계만_버리고_나머지는_남깁니다(meeting: MeetingInput) -> None:
    """관계 하나가 틀렸다고 영역 전체를 버리면 맞는 관계까지 잃습니다."""
    kept = draft()
    screening = screen_relations(meeting, RelationDrafts((), (kept, draft(source="D2"))))
    assert (screening.result.relations, [item.reason for item in screening.dropped]) == (
        (resolved(meeting, kept),),
        ["철회한 명제를 끝점으로 썼습니다"],
    )


@pytest.mark.parametrize(
    "broken,why",
    [
        (draft(source="D9"), "명제 D9"),
        (draft(source="X1"), "종류 글자"),
        (draft(citations=(999,)), "근거 번호"),
        (draft(citations=()), "전사 근거"),
    ],
)
def test_해석할_수_없는_관계는_그것만_사유와_함께_버립니다(
    meeting: MeetingInput, broken: RelationDraft, why: str
) -> None:
    """표 밖 라벨, 없는 근거 번호, 근거 없는 제안은 모델이 관계 하나를 잘못 쓴 것입니다.
    어댑터가 해석했다면 여기서 영역 전체가 죽었습니다."""
    screening = screen_relations(meeting, RelationDrafts((), (draft(), broken)))
    assert (len(screening.result.relations), why in screening.dropped[0].reason) == (1, True)


def test_정의가_허용하지_않는_종류는_사유와_함께_버립니다(meeting: MeetingInput) -> None:
    """출력 구조가 막지 못하는 유일한 자리는 여러 종류를 받는 칸입니다. 결정 → 할 일에
    BACKGROUND 를 붙인 초안으로 그 규칙만 봅니다."""
    screening = screen_relations(
        meeting, RelationDrafts((), (draft(kind=MeetingRelationKind.BACKGROUND),))
    )
    assert (screening.result.relations, screening.dropped[0].kind) == (
        (),
        MeetingRelationKind.BACKGROUND,
    )


@pytest.mark.parametrize("label", ["D0", "D3", "T4", "X1", "1", ""])
def test_표_밖_라벨을_거절합니다(meeting: MeetingInput, label: str) -> None:
    """종류 글자가 표를 고르고 번호가 항목을 고릅니다. 둘 중 하나라도 어긋나면 그 명제는 없습니다."""
    with pytest.raises(ValueError):
        resolve_label(meeting, label)


def test_표_밖_라벨의_사유에_그_라벨과_그_종류_표의_크기가_남습니다(meeting: MeetingInput) -> None:
    """운영 로그만으로 모델이 어느 칸에 어떤 번호를 냈는지 가릴 수 있어야 합니다(APP-732)."""
    with pytest.raises(ValueError, match=r"^명제 D3 이 모델 입력에 없습니다\(DECISION 2개\)$"):
        resolve_label(meeting, "D3")


@pytest.mark.parametrize("label", ["D1(결정): 배터리 선택을 잠정안으로 구분", "[D1] 배터리", " D1"])
def test_라벨_뒤에_붙은_설명은_읽지_않고_앞의_라벨로_되돌립니다(
    meeting: MeetingInput, label: str
) -> None:
    assert resolve_label(meeting, label) == resolve_label(meeting, "D1")


def test_라벨은_종류마다_따로_매겨집니다(meeting: MeetingInput) -> None:
    """전역 순서로 셋째인 할 일이 T1 입니다. 철회된 결정도 표에는 있어 D2 입니다."""
    assert (resolve_label(meeting, "T1"), resolve_label(meeting, "d2")) == (
        meeting.proposals[2].reference,
        meeting.proposals[4].reference,
    )


@pytest.mark.parametrize("numbers", [(0,), (-1,), (1, 5)])
def test_없는_전사_번호를_포함하면_전체_참조_복원을_실패시킵니다(
    meeting: MeetingInput, numbers: tuple[int, ...]
) -> None:
    with pytest.raises(ValueError, match="근거 번호"):
        resolve_citations(meeting, numbers)


def test_근거_네_개를_세_개로_자르지_않습니다(meeting: MeetingInput) -> None:
    assert resolve_citations(meeting, (1, 2, 3, 4)) == tuple(item.id for item in meeting.utterances)


def test_같은_근거_번호를_두_번_내면_처음_순서대로_한_번만_남깁니다(meeting: MeetingInput) -> None:
    ids = [item.id for item in meeting.utterances]
    assert resolve_citations(meeting, (2, 1, 2, 1)) == (ids[1], ids[0])


def test_동일_관계만_중복_제거합니다(meeting: MeetingInput) -> None:
    item = draft()
    assert screened(meeting, item, item).relations == (resolved(meeting, item),)


def test_같은_관계의_판단이_갈리면_하나로_합쳐_불확실로_둡니다(meeting: MeetingInput) -> None:
    """모델 스스로 확신하지 못한 관계입니다. 앞의 것을 고르는 것은 근거가 없습니다."""
    item = draft()
    screening = screen_relations(
        meeting, RelationDrafts((), (item, replace(item, judgment=RelationJudgment.UNCERTAIN)))
    )
    assert (screening.result.relations, screening.merged) == (
        (replace(resolved(meeting, item), judgment=RelationJudgment.UNCERTAIN),),
        1,
    )


def test_불확실_판단은_관계_없음과_구분됩니다(meeting: MeetingInput) -> None:
    item = replace(
        draft(),
        judgment=RelationJudgment.UNCERTAIN,
        citations=(),
        reason="인과를 확인할 근거가 부족합니다.",
    )
    assert screened(meeting, item).relations == (resolved(meeting, item),)


def test_맥락_설명도_없는_근거를_버리지_않습니다(meeting: MeetingInput) -> None:
    """근거 번호가 없는 맥락 설명은 그것만 빠지고 사유가 남습니다."""
    context = ContextDraft("D1", "도입 배경입니다.", (999,), RelationJudgment.PROPOSED)
    screening = screen_relations(meeting, RelationDrafts((context,), ()))
    assert (screening.result.contexts, screening.dropped[0].kind) == ((), None)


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


def test_평가_실패가_관계_성공을_지우지_않습니다() -> None:
    success = RegionSuccess(Tsid(400), RelationResult((), ()))
    result = MeetingResult(
        frozenset({AnalysisRegion.RELATIONS, AnalysisRegion.EVALUATION}),
        success,
        RegionFailure("MODEL_FAILED", "평가 호출에 실패했습니다."),
        None,
    )
    assert result.relations == success


def test_평가_불가와_실행_실패는_다릅니다() -> None:
    evaluation = EvaluationResult((), "빈 회의", "근거 기반 평가", "전사가 없습니다.")
    result = MeetingResult(
        frozenset({AnalysisRegion.EVALUATION}),
        None,
        RegionSuccess(Tsid(400), evaluation),
        None,
    )
    assert isinstance(result.evaluation, RegionSuccess)


@pytest.mark.parametrize(
    "requested", [frozenset(AnalysisRegion), frozenset({AnalysisRegion.EVALUATION}), frozenset()]
)
def test_요청_영역과_누락된_결과를_혼동하지_않습니다(requested: frozenset[AnalysisRegion]) -> None:
    with pytest.raises(ValueError):
        MeetingResult(requested, RegionSuccess(Tsid(400), RelationResult((), ())), None, None)


def test_미요청_평가의_부재는_허용합니다() -> None:
    result = MeetingResult(
        frozenset({AnalysisRegion.RELATIONS}),
        RegionSuccess(Tsid(400), RelationResult((), ())),
        None,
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
    assert screen_relations(empty, RelationDrafts((), ())).result == RelationResult((), ())


def test_평가의_관찰을_전부_버리면_빈_평가를_성공으로_세지_않습니다(meeting: MeetingInput) -> None:
    with pytest.raises(ValueError, match="평가 불가"):
        screen_evaluation(meeting, evaluation(observation(("D99",))))
