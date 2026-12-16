from dataclasses import replace

import pytest

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto, ProposalReferenceDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.meeting_analysis.references import (
    resolve_citations,
    resolve_label,
)
from heymoa.domain.value_objects.proposals.proposal import CloseReason, ProposalStatus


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
