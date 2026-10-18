from dataclasses import replace
from datetime import UTC, datetime

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.meeting_links import (
    PriorAgendaDto,
    PriorAgendaLinkDto,
    PriorNoteDto,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.infrastructure.persistence.runs.meeting_archive import input_version


def test_이전_참조가_없는_지난_안건은_옛_digest를_유지합니다(meeting: MeetingInputDto) -> None:
    agenda = PriorAgendaDto(Tsid(71), "앞선 안건", False, (), (), (), ())
    note = PriorNoteDto(Tsid(70), datetime(2026, 9, 10, tzinfo=UTC), (), (agenda,), ())

    # 필드 추가 전 DTO와 보관 코드로 잰 값입니다.
    assert input_version(replace(meeting, prior_notes=(note,))) == (
        "1e3713afd8e43b5b412ccbc30257f0c515b8c23a0ee4570d4855c644cf2e43db"
    )


def test_이전_참조가_바뀌면_입력_digest도_바뀝니다(meeting: MeetingInputDto) -> None:
    agenda = PriorAgendaDto(Tsid(71), "앞선 안건", False, (), (), (), ())
    note = PriorNoteDto(Tsid(70), datetime(2026, 9, 10, tzinfo=UTC), (), (agenda,), ())
    before = replace(meeting, prior_notes=(note,))
    linked = replace(agenda, previous=PriorAgendaLinkDto(Tsid(60), Tsid(61)))
    after = replace(meeting, prior_notes=(replace(note, agendas=(linked,)),))

    assert input_version(before) != input_version(after)
