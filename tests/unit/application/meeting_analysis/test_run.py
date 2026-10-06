from dataclasses import replace
from datetime import UTC, datetime

import pytest

from heymoa.application.dto.meeting_analysis.result import AnalysisRegion, RegionFailureDto
from heymoa.application.dto.meeting_analysis.run import (
    ArchivedRegionDto,
    MeetingAnalysisRunDto,
    MeetingRunConflictError,
    MeetingRunStatus,
)
from heymoa.application.identifiers.tsid import Tsid

OWNER = Tsid(10)
LEASE = datetime(2026, 9, 29, 10, 1, tzinfo=UTC)
RELATION = ArchivedRegionDto(AnalysisRegion.RELATIONS, Tsid(20), b'{"relations":[]}', None)
EVALUATION = ArchivedRegionDto(
    AnalysisRegion.EVALUATION, None, None, RegionFailureDto("FAILED", "실패했습니다.")
)


@pytest.fixture
def accepted() -> MeetingAnalysisRunDto:
    return MeetingAnalysisRunDto(
        Tsid(1),
        Tsid(2),
        "input-1",
        frozenset({AnalysisRegion.RELATIONS, AnalysisRegion.EVALUATION}),
        "https://server.test/callback",
        b"input",
        MeetingRunStatus.ACCEPTED,
        None,
        (),
        Tsid(200),
        Tsid(201),
    )


def test_상태_전이는_원래_값을_변경하지_않습니다(accepted: MeetingAnalysisRunDto) -> None:
    running = accepted.claim(OWNER, LEASE)
    partial = running.record_region(OWNER, RELATION)
    terminal = partial.record_region(OWNER, EVALUATION)
    assert (
        accepted.status,
        running.results,
        partial.results,
        terminal.status,
        terminal.results,
    ) == (
        MeetingRunStatus.ACCEPTED,
        (),
        (RELATION,),
        MeetingRunStatus.TERMINAL,
        (RELATION, EVALUATION),
    )


def test_영역_도착_순서가_달라도_결과는_같습니다(accepted: MeetingAnalysisRunDto) -> None:
    running = accepted.claim(OWNER, LEASE)
    assert running.record_region(OWNER, RELATION).record_region(OWNER, EVALUATION) == (
        running.record_region(OWNER, EVALUATION).record_region(OWNER, RELATION)
    )


def test_중단은_보관한_결과를_보존합니다(accepted: MeetingAnalysisRunDto) -> None:
    partial = accepted.claim(OWNER, LEASE).record_region(OWNER, RELATION)
    terminal = partial.interrupt(OWNER)
    assert terminal.results == (
        RELATION,
        ArchivedRegionDto(
            AnalysisRegion.EVALUATION,
            None,
            None,
            RegionFailureDto("EXECUTION_INTERRUPTED", "실행이 중단되어 새 생성 요청이 필요합니다."),
        ),
    )


def test_종결_재전달과_동일_결과_재보관은_멱등입니다(accepted: MeetingAnalysisRunDto) -> None:
    terminal = (
        accepted.claim(OWNER, LEASE).record_region(OWNER, RELATION).record_region(OWNER, EVALUATION)
    )
    assert terminal.interrupt(OWNER).record_region(OWNER, RELATION) == terminal


@pytest.mark.parametrize(
    "action", ["start", "overwrite", "late", "owner", "unrequested", "snapshot"]
)
def test_허용하지_않는_변경을_DB_없이_거절합니다(
    accepted: MeetingAnalysisRunDto, action: str
) -> None:
    running = accepted.claim(OWNER, LEASE)
    with pytest.raises(MeetingRunConflictError):
        if action == "start":
            running.claim(OWNER, LEASE)
        elif action == "overwrite":
            running.record_region(OWNER, RELATION).record_region(
                OWNER, replace(RELATION, version=Tsid(21))
            )
        elif action == "late":
            running.interrupt(OWNER).record_region(OWNER, RELATION)
        elif action == "owner":
            running.record_region(Tsid(99), RELATION)
        elif action == "unrequested":
            replace(accepted, requested=frozenset({AnalysisRegion.RELATIONS})).claim(
                OWNER, LEASE
            ).record_region(OWNER, EVALUATION)
        else:
            accepted.require_snapshot(b"changed")


def test_끊긴_실행은_한_번만_정해진_영역을_남기고_접수로_돌립니다(
    accepted: MeetingAnalysisRunDto,
) -> None:
    """한 번 콜백에 실린 영역은 같은 실행 안에서 바뀌지 않아야 해 다시 만들지 않습니다."""
    partial = accepted.claim(OWNER, LEASE).record_region(OWNER, RELATION)

    restarted = partial.restart(OWNER)

    assert (restarted.status, restarted.claimed_by, restarted.results) == (
        MeetingRunStatus.ACCEPTED,
        None,
        (RELATION,),
    )
    assert restarted.restarted
    again = restarted.claim(Tsid(11), LEASE)
    with pytest.raises(MeetingRunConflictError):
        again.restart(Tsid(11))


def test_다른_소유자나_실행_중이_아닌_기록은_다시_돌리지_않습니다(
    accepted: MeetingAnalysisRunDto,
) -> None:
    with pytest.raises(MeetingRunConflictError):
        accepted.claim(OWNER, LEASE).restart(Tsid(99))
    with pytest.raises(MeetingRunConflictError):
        accepted.claim(OWNER, LEASE).interrupt(OWNER).restart(OWNER)


def test_우리가_끈_실행은_재시작_횟수를_쓰지_않고_접수로_돌립니다(
    accepted: MeetingAnalysisRunDto,
) -> None:
    partial = accepted.claim(OWNER, LEASE).record_region(OWNER, RELATION)

    released = partial.unclaim(OWNER)

    assert (released.status, released.claimed_by, released.results, released.restarted) == (
        MeetingRunStatus.ACCEPTED,
        None,
        (RELATION,),
        False,
    )
    with pytest.raises(MeetingRunConflictError):
        released.unclaim(OWNER)


def test_만료된_담당이라도_자기_소유면_기한을_늘립니다(accepted: MeetingAnalysisRunDto) -> None:
    """DB 장애조치 뒤 복귀한 소유자가 임대를 되찾는 길입니다. 아무도 넘겨받지 않았으면 낭비가 없습니다."""
    running = accepted.claim(OWNER, LEASE)
    later = LEASE.replace(minute=5)

    assert running.renew_claim(OWNER, later).claimed_until == later


@pytest.mark.parametrize(
    ("run", "owner"),
    [
        (lambda a: a.claim(OWNER, LEASE), Tsid(11)),
        (lambda a: a, OWNER),
    ],
    ids=["다른_소유자", "접수"],
)
def test_다른_소유자나_실행_중이_아닌_기록은_기한을_늘리지_못합니다(
    accepted: MeetingAnalysisRunDto, run: object, owner: Tsid
) -> None:
    with pytest.raises(MeetingRunConflictError):
        run(accepted).renew_claim(owner, LEASE)  # type: ignore[operator]


def test_자기가_종결한_실행의_갱신은_그대로_둡니다(accepted: MeetingAnalysisRunDto) -> None:
    """결과를 보내는 사이 갱신이 돌아도 소유권을 잃은 것이 아닙니다. 충돌로 보면 callback 이 취소됩니다."""
    terminal = (
        accepted.claim(OWNER, LEASE).record_region(OWNER, RELATION).record_region(OWNER, EVALUATION)
    )

    assert terminal.renew_claim(OWNER, LEASE.replace(minute=9)) == terminal


def test_아직_정해지지_않은_영역을_압니다(accepted: MeetingAnalysisRunDto) -> None:
    partial = accepted.claim(OWNER, LEASE).record_region(OWNER, EVALUATION)
    assert partial.pending_regions == frozenset({AnalysisRegion.RELATIONS})
