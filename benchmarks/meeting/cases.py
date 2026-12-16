"""회의 분석 케이스 파일을 제품의 회의 분석 입력으로 읽습니다.

파일 모양은 `tests/fixtures/meeting_analysis/smoke/` 와 같고, 그 smoke 들도 `read_meeting_input` 으로 읽습니다 —
발화 시각은 순번 × 1000ms, 화자 표시 문자열이 곧 화자 id 이자 이름(`unknown` 도 한 화자), 명제의 `resolves`
는 같은 파일 안 명제의 revision 을 붙여 가리킵니다. 읽는 곳이 하나라 smoke 와 벤치마크가 같은 입력을 잽니다.
"""

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from benchmarks.datasets.loading import TranscriptSession
from benchmarks.datasets.restore import segment_id_of
from benchmarks.experiment.recording import Row
from benchmarks.grading.rule_checks import RuleCheck, Verdict
from benchmarks.meeting.checks import MeetingRule, check_outputs
from benchmarks.meeting.expectations import MeetingExpectation
from benchmarks.meeting.outputs import RegionOutputs
from heymoa.application.dto.meeting_analysis.input import (
    AppliedRangeDto,
    MeetingInputDto,
    MeetingProposalDto,
    MeetingSpeakerDto,
    MeetingUtteranceDto,
    OriginalCitationDto,
    ProposalReferenceDto,
    SourceReadDto,
)
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.domain.value_objects.live_dispatch import ApplyStatus
from heymoa.domain.value_objects.proposals.change import CitationRole
from heymoa.domain.value_objects.proposals.proposal import CloseReason, ProposalKind, ProposalStatus

__all__ = [
    "MeetingCase",
    "load_cases",
    "meeting_input_from_session",
    "read_meeting_input",
    "to_meeting_input",
]

_MS_PER_SEQUENCE = 1000
"""굳힌 전사에 발화 시각이 없어 순번으로 채웁니다. 관계·평가·요약은 시각을 읽지 않습니다."""

_ANALYSIS_DATE = date(2026, 9, 11)
"""smoke 와 같은 기준일입니다. 상대 기한을 이 날로 계산하므로 케이스끼리 바꾸지 않습니다."""


@dataclass(frozen=True, slots=True)
class MeetingCase:
    inputs: MeetingInputDto
    expectation: MeetingExpectation | None
    """`expect/` 에 같은 이름 파일이 없으면 없습니다. 규칙 층이 대조를 미적용으로 셉니다."""

    def check(self, row: Row) -> tuple[RuleCheck, ...]:
        """이 케이스를 돌린 기록 줄 하나에 규칙 층 전부(산출 규칙과 기대값 대조)를 적용합니다."""
        produced = check_outputs(row, self.inputs)
        if self.expectation is None:
            missing = RuleCheck(
                MeetingRule.EXPECTATION, "expect", Verdict.NOT_APPLIED, "기대값이 없습니다"
            )
            return (*produced, missing)
        return (*produced, *self.expectation.check(RegionOutputs.from_row(row)))


def load_cases(folder: Path) -> dict[str, MeetingCase]:
    """최상위 JSON 하나가 케이스 하나입니다. 기대값은 `expect/` 의 같은 이름 파일입니다."""
    return {path.stem: _load_case(path) for path in sorted(folder.glob("*.json"))}


def _load_case(path: Path) -> MeetingCase:
    expected = path.parent / "expect" / path.name
    expectation = (
        MeetingExpectation.model_validate_json(expected.read_text(encoding="utf-8"))
        if expected.is_file()
        else None
    )
    return MeetingCase(read_meeting_input(path), expectation)


def read_meeting_input(path: Path) -> MeetingInputDto:
    """smoke 모양의 회의 JSON 파일 하나를 회의 입력으로 읽습니다."""
    return to_meeting_input(json.loads(path.read_text(encoding="utf-8")))


def meeting_input_from_session(
    session: TranscriptSession, proposals: tuple[MeetingProposalDto, ...]
) -> MeetingInputDto:
    """실시간 세션과 누적 명제를 회의 뒤 분석의 전체 원본으로 옮깁니다."""
    utterances = tuple(
        MeetingUtteranceDto(
            segment_id_of(session.session_id, line.sequence),
            line.sequence,
            line.text,
            line.speaker,
            line.finalized_after_ms,
        )
        for line in session.utterances
    )
    speakers = tuple(
        MeetingSpeakerDto(speaker, speaker)
        for speaker in dict.fromkeys(line.speaker for line in session.utterances)
        if speaker is not None
    )
    return MeetingInputDto(
        note_id=Tsid(1),
        project_id=Tsid(2),
        read=_build_complete_read(utterances[-1].sequence),
        proposals=proposals,
        utterances=utterances,
        speakers=speakers,
        analysis_date=_ANALYSIS_DATE,
        approval_version=0,
        participants=(),
        agendas=(),
    )


def to_meeting_input(raw: dict[str, Any]) -> MeetingInputDto:
    """smoke 모양의 회의 JSON 을 회의 입력으로 읽습니다. 프로젝트 관계 케이스의 `meeting` 도 이것으로 읽습니다."""
    utterances = _to_utterances(raw["utterances"])
    return MeetingInputDto(
        note_id=Tsid(1),
        project_id=Tsid(2),
        read=_build_complete_read(utterances[-1].sequence),
        proposals=_to_proposals(raw["proposals"]),
        utterances=utterances,
        speakers=tuple(
            MeetingSpeakerDto(s, s)
            for s in dict.fromkeys(u["speaker"] for u in raw["utterances"])
            if s is not None
        ),
        analysis_date=_ANALYSIS_DATE,
        approval_version=0,
        participants=(),
        agendas=(),
    )


def _to_utterances(raw: list[dict[str, Any]]) -> tuple[MeetingUtteranceDto, ...]:
    return tuple(
        MeetingUtteranceDto(
            parse_tsid(u["id"]),
            u["sequence"],
            u["text"],
            u["speaker"],
            u["sequence"] * _MS_PER_SEQUENCE,
        )
        for u in raw
    )


def _build_complete_read(last: int) -> SourceReadDto:
    """첫 발화부터 `last` 까지 적용이 끝난 전사를 한 번에 읽은 것으로 둡니다."""
    return SourceReadDto(
        last,
        True,
        True,
        (AppliedRangeDto(Tsid(3), 1, last, ApplyStatus.APPLIED),),
    )


def _to_proposals(raw: list[dict[str, Any]]) -> tuple[MeetingProposalDto, ...]:
    revisions = {p["id"]: p["revision"] for p in raw}
    return tuple(
        MeetingProposalDto(
            reference=ProposalReferenceDto(parse_tsid(p["id"]), p["revision"]),
            kind=ProposalKind(p["kind"]),
            content=p["content"],
            status=ProposalStatus(p["status"]),
            close_reason=CloseReason(p["closeReason"]) if p["closeReason"] else None,
            citations=tuple(
                OriginalCitationDto(parse_tsid(c["segmentId"]), CitationRole(c["role"]))
                for c in p["citations"]
            ),
            resolves=ProposalReferenceDto(parse_tsid(p["resolves"]), revisions[p["resolves"]])
            if p["resolves"]
            else None,
        )
        for p in raw
    )
