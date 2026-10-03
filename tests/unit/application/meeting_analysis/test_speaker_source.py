from dataclasses import replace
from hashlib import sha256

import pytest
from tests.unit.application.meeting_analysis.test_readiness import history

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJobDto
from heymoa.application.dto.meeting_analysis.progress import AnalysisProgressDto
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.dto.project_knowledge import KnowledgeReaderDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.services.meeting_analysis.meeting_readiness_service import assess_readiness
from heymoa.infrastructure.persistence.runs.meeting_archive import input_version, snapshot_job

__all__ = ["history"]


def _source(meeting: MeetingInputDto, targets: tuple[Tsid, ...] | None) -> MeetingInputDto:
    return replace(
        meeting,
        read=replace(
            meeting.read,
            transcript_revision=None,
            speaker_revision=None,
            speaker_source_revision=None,
            speaker_source_segment_ids=targets,
        ),
    )


def test_실제_처리_대상이_전체와_같으면_인공_revision_없이_준비됩니다(
    meeting: MeetingInputDto, history: AnalysisProgressDto
) -> None:
    source = _source(meeting, tuple(item.id for item in reversed(meeting.utterances)))
    assert assess_readiness(source, history) is None


@pytest.mark.parametrize("change", ["missing", "foreign", "empty", "absent"])
def test_옛_처리_대상이나_출처_부재는_현재_전체_처리_성공이_아닙니다(
    meeting: MeetingInputDto, history: AnalysisProgressDto, change: str
) -> None:
    ids = tuple(item.id for item in meeting.utterances)
    targets = {"missing": ids[:-1], "foreign": (*ids, Tsid(999)), "empty": (), "absent": None}
    failure = assess_readiness(_source(meeting, targets[change]), history)
    assert failure is not None and failure.code == (
        "SOURCE_BINDING_UNAVAILABLE" if change == "absent" else "NEW_SOURCE_REQUIRED"
    )


def test_대상_중복은_집합으로_숨기지_않습니다(meeting: MeetingInputDto) -> None:
    with pytest.raises(ValueError, match="대상 ID가 중복"):
        _source(meeting, (meeting.utterances[0].id, meeting.utterances[0].id))


def test_목록이_맞아도_처리실패나_버전모순을_승격하지_않습니다(
    meeting: MeetingInputDto, history: AnalysisProgressDto
) -> None:
    source = _source(meeting, tuple(item.id for item in meeting.utterances))
    for read in (
        replace(source.read, speakers_processed=False),
        replace(source.read, transcript_revision=2, speaker_source_revision=1),
    ):
        assert assess_readiness(replace(source, read=read), history) is not None


@pytest.mark.parametrize("targets", [None, (), (Tsid(999),)])
def test_빈_회의도_다른_처리_대상을_숨기지_않습니다(
    meeting: MeetingInputDto, targets: tuple[Tsid, ...] | None
) -> None:
    empty = replace(
        _source(meeting, targets),
        utterances=(),
        proposals=(),
        speakers=(),
        read=replace(_source(meeting, targets).read, boundary_sequence=0, applies=()),
    )
    assert (assess_readiness(empty, AnalysisProgressDto(None, ())) is None) is (not targets)


def test_출처_필드가_없으면_입력과_보관_digest가_고정됩니다(meeting: MeetingInputDto) -> None:
    # 분석 기준 날짜·참여자·사전 안건·발화 시각을 더한 입력(APP-569)에서 잰 digest입니다.
    version = input_version(meeting)
    job = MeetingAnalysisJobDto(
        Tsid(1),
        Tsid(2),
        meeting,
        version,
        frozenset({AnalysisRegion.RELATIONS, AnalysisRegion.EVALUATION}),
        CallbackTarget(
            "https://server.test/internal/v1/callbacks/meeting-analyses/0000000000001", "secret"
        ),
        KnowledgeReaderDto(Tsid(1), Tsid(2)),
    )
    assert version == "80c90b6012cb7214f2fa528dabb111f9be0bc15bdcdb3cff5de0764cba657f76"
    assert (
        sha256(snapshot_job(job)).hexdigest()
        == "c1ba044dce5ffc0f3d57047d299f3829f218128934b385105772a6ce43be5dde"
    )
    supplied = replace(meeting, read=replace(meeting.read, speaker_source_segment_ids=()))
    assert input_version(supplied) != version
