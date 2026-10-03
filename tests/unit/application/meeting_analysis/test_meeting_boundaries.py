from dataclasses import replace

import pytest

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto, ProposalReferenceDto
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    EvaluationAxis,
    EvaluationDraftsDto,
    EvaluationObservationDto,
    EvaluationResultDto,
    MeetingResultDto,
    ObservationDraftDto,
    RegionFailureDto,
    RegionSuccessDto,
    RelationResultDto,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.meeting_analysis.references import (
    resolve_citations,
    resolve_label,
    screen_evaluation,
)
from heymoa.domain.value_objects.proposal import CloseReason, ProposalStatus


def observation(proposals: tuple[str, ...] = ("Q1",)) -> ObservationDraftDto:
    return ObservationDraftDto(
        EvaluationAxis.REMAINING_QUESTIONS,
        "캐시 위치 질문은 해소되었습니다.",
        "적용 이후 결과를 확인해 주세요.",
        proposals,
        (3,),
    )


def evaluation(*observations: ObservationDraftDto) -> EvaluationDraftsDto:
    return EvaluationDraftsDto(observations, "전체 회의", "질문의 명시적 답변을 확인합니다.", None)


def test_해결된_질문을_평가_근거로_보존합니다(meeting: MeetingInputDto) -> None:
    expected = EvaluationObservationDto(
        EvaluationAxis.REMAINING_QUESTIONS,
        "캐시 위치 질문은 해소되었습니다.",
        "적용 이후 결과를 확인해 주세요.",
        (resolve_label(meeting, "Q1"),),
        resolve_citations(meeting, (3,)),
    )
    assert screen_evaluation(meeting, evaluation(observation())).result.observations == (expected,)


def test_평가에서_되돌리지_못한_관찰만_버리고_나머지는_남깁니다(meeting: MeetingInputDto) -> None:
    """관찰 하나의 라벨이 표 밖이라고 평가 영역 전체를 버리지 않습니다(APP-781)."""
    screening = screen_evaluation(meeting, evaluation(observation(("D99",)), observation()))
    assert (len(screening.result.observations), len(screening.dropped)) == (1, 1)


@pytest.mark.parametrize("label", ["D0", "D3", "T4", "X1", "1", ""])
def test_표_밖_라벨을_거절합니다(meeting: MeetingInputDto, label: str) -> None:
    """종류 글자가 표를 고르고 번호가 항목을 고릅니다. 둘 중 하나라도 어긋나면 그 명제는 없습니다."""
    with pytest.raises(ValueError):
        resolve_label(meeting, label)


def test_표_밖_라벨의_사유에_그_라벨과_그_종류_표의_크기가_남습니다(
    meeting: MeetingInputDto,
) -> None:
    """운영 로그만으로 모델이 어느 칸에 어떤 번호를 냈는지 가릴 수 있어야 합니다(APP-732)."""
    with pytest.raises(ValueError, match=r"^명제 D3 이 모델 입력에 없습니다\(DECISION 2개\)$"):
        resolve_label(meeting, "D3")


def test_라벨은_종류마다_따로_매겨집니다(meeting: MeetingInputDto) -> None:
    """전역 순서로 셋째인 할 일이 T1 입니다. 철회된 결정도 표에는 있어 D2 입니다."""
    assert (resolve_label(meeting, "T1"), resolve_label(meeting, "d2")) == (
        meeting.proposals[2].reference,
        meeting.proposals[4].reference,
    )


@pytest.mark.parametrize("numbers", [(0,), (-1,), (1, 5)])
def test_없는_전사_번호를_포함하면_전체_참조_복원을_실패시킵니다(
    meeting: MeetingInputDto, numbers: tuple[int, ...]
) -> None:
    with pytest.raises(ValueError, match="근거 번호"):
        resolve_citations(meeting, numbers)


def test_근거_네_개를_세_개로_자르지_않습니다(meeting: MeetingInputDto) -> None:
    assert resolve_citations(meeting, (1, 2, 3, 4)) == tuple(item.id for item in meeting.utterances)


def test_같은_근거_번호를_두_번_내면_처음_순서대로_한_번만_남깁니다(
    meeting: MeetingInputDto,
) -> None:
    ids = [item.id for item in meeting.utterances]
    assert resolve_citations(meeting, (2, 1, 2, 1)) == (ids[1], ids[0])


@pytest.mark.parametrize(
    "failure", ["duplicate", "revision", "speaker", "citation", "closed_issue"]
)
def test_깨진_원본은_접수용_입력으로_만들지_않습니다(
    meeting: MeetingInputDto, failure: str
) -> None:
    with pytest.raises(ValueError):
        match failure:
            case "duplicate":
                replace(meeting, proposals=meeting.proposals + (meeting.proposals[0],))
            case "revision":
                item = replace(meeting.proposals[1], resolves=ProposalReferenceDto(Tsid(6), 2))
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
    success = RegionSuccessDto(Tsid(400), RelationResultDto((), ()))
    result = MeetingResultDto(
        frozenset({AnalysisRegion.RELATIONS, AnalysisRegion.EVALUATION}),
        success,
        RegionFailureDto("MODEL_FAILED", "평가 호출에 실패했습니다."),
        None,
    )
    assert result.relations == success


def test_평가_불가와_실행_실패는_다릅니다() -> None:
    evaluation = EvaluationResultDto((), "빈 회의", "근거 기반 평가", "전사가 없습니다.")
    result = MeetingResultDto(
        frozenset({AnalysisRegion.EVALUATION}),
        None,
        RegionSuccessDto(Tsid(400), evaluation),
        None,
    )
    assert isinstance(result.evaluation, RegionSuccessDto)


@pytest.mark.parametrize(
    "requested", [frozenset(AnalysisRegion), frozenset({AnalysisRegion.EVALUATION}), frozenset()]
)
def test_요청_영역과_누락된_결과를_혼동하지_않습니다(requested: frozenset[AnalysisRegion]) -> None:
    with pytest.raises(ValueError):
        MeetingResultDto(
            requested, RegionSuccessDto(Tsid(400), RelationResultDto((), ())), None, None
        )


def test_미요청_평가의_부재는_허용합니다() -> None:
    result = MeetingResultDto(
        frozenset({AnalysisRegion.RELATIONS}),
        RegionSuccessDto(Tsid(400), RelationResultDto((), ())),
        None,
        None,
    )
    assert result.evaluation is None


def test_평가_관찰_누락을_정상_빈_평가로_채우지_않습니다() -> None:
    with pytest.raises(ValueError, match="평가 불가"):
        EvaluationResultDto((), "전체 회의", "근거 기반 평가")


def test_평가의_관찰을_전부_버리면_빈_평가를_성공으로_세지_않습니다(
    meeting: MeetingInputDto,
) -> None:
    with pytest.raises(ValueError, match="평가 불가"):
        screen_evaluation(meeting, evaluation(observation(("D99",))))
