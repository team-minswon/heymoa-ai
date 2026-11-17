import asyncio
import json
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import delete, event, insert, text, update
from sqlalchemy.orm import Session, sessionmaker

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJobDto
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    RegionFailureDto,
    RegionSuccessDto,
    RelationResultDto,
)
from heymoa.application.dto.meeting_analysis.run import (
    MeetingNoteDeletedError,
    MeetingRunConflictError,
    MeetingRunStatus,
)
from heymoa.application.dto.project_knowledge import KnowledgeReaderDto
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.interfaces.deletion.deleted_notes import NoteDeletionDto
from heymoa.application.policies.callback import CallbackTarget
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.deletion.note_dao import DeletedNoteDao
from heymoa.infrastructure.persistence.runs.meeting_analysis_run_dao import MeetingAnalysisRunDao
from heymoa.infrastructure.persistence.runs.records import MeetingRunRecord
from tests.doubles.database import database_for
from tests.doubles.run_claims import claim, interrupt
from tests.unit.application.meeting_analysis import conftest as base

# 행 잠금·연결 오류 주입·정리 범위를 같은 DB fixture로 유지하려고 저장 경계 검증을 함께 둡니다.
meeting = base.meeting
OWNER = Tsid(901)
LEASE = 60.0


@pytest.fixture
def database(schema: str) -> Iterator[TransactionRunner]:
    made = database_for(schema)
    yield made
    made.engine.dispose()


@pytest.fixture
def factory(database: TransactionRunner) -> Iterator[Callable[[], Session]]:
    """시험이 행을 직접 넣고 보는 세션입니다. 끝나면 실행 행을 지웁니다."""
    sessions = sessionmaker(database.engine)
    yield sessions
    with sessions() as session, session.begin():
        session.execute(delete(MeetingRunRecord))


@pytest.fixture
def job(meeting: MeetingInputDto) -> MeetingAnalysisJobDto:
    return MeetingAnalysisJobDto(
        new_tsid(),
        new_tsid(),
        meeting,
        "input-1",
        frozenset({AnalysisRegion.RELATIONS, AnalysisRegion.EVALUATION}),
        CallbackTarget("https://server.test/callback", "secret-not-stored"),
        KnowledgeReaderDto(Tsid(1), Tsid(2)),
    )


async def test_동시_중복_접수는_첫_실행으로_수렴합니다(
    database: TransactionRunner, factory: Any, job: MeetingAnalysisJobDto
) -> None:
    runs = MeetingAnalysisRunDao(database)
    accepted = await asyncio.gather(
        runs.get_or_create(job), runs.get_or_create(replace(job, run_id=new_tsid()))
    )
    assert accepted[0] == accepted[1]


@pytest.mark.parametrize("change", ["input", "regions", "callback"])
async def test_같은_요청의_다른_내용은_충돌입니다(
    database: TransactionRunner, factory: Any, job: MeetingAnalysisJobDto, change: str
) -> None:
    runs = MeetingAnalysisRunDao(database)
    await runs.get_or_create(job)
    changed = {
        "input": replace(job, inputs=replace(job.inputs, project_id=Tsid(909))),
        "regions": replace(job, requested=frozenset({AnalysisRegion.RELATIONS})),
        "callback": replace(job, callback=CallbackTarget("https://server.test/other", None)),
    }[change]
    with pytest.raises(MeetingRunConflictError):
        await runs.get_or_create(changed)


async def test_토큰_교체는_요청_충돌이나_토큰_보관을_만들지_않습니다(
    database: TransactionRunner, factory: Any, job: MeetingAnalysisJobDto
) -> None:
    runs = MeetingAnalysisRunDao(database)
    first = await runs.get_or_create(job)
    again = await runs.get_or_create(
        replace(job, callback=replace(job.callback, token=str(new_tsid())))
    )
    assert first == again and b"secret" not in first.snapshot


async def test_부분_보관_뒤_재진입은_성공을_보존하고_늦은_쓰기를_거절합니다(
    database: TransactionRunner, factory: Any, job: MeetingAnalysisJobDto
) -> None:
    runs = MeetingAnalysisRunDao(database)
    await runs.get_or_create(job)
    await runs.update(job.run_id, claim(OWNER, LEASE))
    saved = await runs.update_region(
        job.run_id,
        OWNER,
        AnalysisRegion.RELATIONS,
        RegionSuccessDto(Tsid(902), RelationResultDto()),
    )
    restarted = MeetingAnalysisRunDao(database)
    terminal = await restarted.update(job.run_id, interrupt(OWNER))
    assert (terminal.status, terminal.results[0], terminal.results[1].failure) == (
        MeetingRunStatus.TERMINAL,
        saved.results[0],
        RegionFailureDto("EXECUTION_INTERRUPTED", "실행이 중단되어 새 생성 요청이 필요합니다."),
    )
    with pytest.raises(MeetingRunConflictError):
        await runs.update_region(
            job.run_id,
            OWNER,
            AnalysisRegion.EVALUATION,
            RegionFailureDto("LATE", "늦은 실패입니다."),
        )


async def test_영역_셋의_부분_보관은_관계_성공과_요약_실패를_함께_종결합니다(
    database: TransactionRunner, factory: Any, job: MeetingAnalysisJobDto
) -> None:
    three = replace(job, requested=frozenset(AnalysisRegion))
    runs = MeetingAnalysisRunDao(database)
    await runs.get_or_create(three)
    await runs.update(three.run_id, claim(OWNER, LEASE))
    await runs.update_region(
        three.run_id,
        OWNER,
        AnalysisRegion.RELATIONS,
        RegionSuccessDto(Tsid(902), RelationResultDto()),
    )
    await runs.update_region(
        three.run_id,
        OWNER,
        AnalysisRegion.SUMMARY,
        RegionFailureDto("INVALID_OUTPUT", "영역 출력 검증에 실패했습니다."),
    )
    terminal = await runs.update_region(
        three.run_id,
        OWNER,
        AnalysisRegion.EVALUATION,
        RegionFailureDto("GENERATION_TIMEOUT", "영역 생성 제한 시간을 넘었습니다."),
    )
    saved = await runs.find_by_id(three.run_id)
    assert saved == terminal and saved is not None
    assert [(item.region, item.failure is None) for item in saved.results] == [
        (AnalysisRegion.RELATIONS, True),
        (AnalysisRegion.EVALUATION, False),
        (AnalysisRegion.SUMMARY, False),
    ]


async def test_중복_영역_보관은_같은_결과만_허용합니다(
    database: TransactionRunner, factory: Any, job: MeetingAnalysisJobDto
) -> None:
    runs = MeetingAnalysisRunDao(database)
    await runs.get_or_create(job)
    await runs.update(job.run_id, claim(OWNER, LEASE))
    result = RegionFailureDto("FAILED", "실패했습니다.")
    saved = await runs.update_region(job.run_id, OWNER, AnalysisRegion.RELATIONS, result)
    assert await runs.update_region(job.run_id, OWNER, AnalysisRegion.RELATIONS, result) == saved
    with pytest.raises(MeetingRunConflictError):
        await runs.update_region(
            job.run_id,
            OWNER,
            AnalysisRegion.RELATIONS,
            RegionFailureDto("OTHER", "다른 결과입니다."),
        )


async def test_다른_소유자와_중복_시작은_거절합니다(
    database: TransactionRunner, factory: Any, job: MeetingAnalysisJobDto
) -> None:
    runs = MeetingAnalysisRunDao(database)
    await runs.get_or_create(job)
    await runs.update(job.run_id, claim(OWNER, LEASE))
    with pytest.raises(MeetingRunConflictError):
        await runs.update(job.run_id, claim(Tsid(999), LEASE))
    with pytest.raises(MeetingRunConflictError):
        await runs.update(job.run_id, interrupt(Tsid(999)))


async def test_없는_보관과_손상된_보관을_구분합니다(
    database: TransactionRunner, factory: Any, job: MeetingAnalysisJobDto
) -> None:
    runs = MeetingAnalysisRunDao(database)
    assert await runs.find_by_id(job.run_id) is None
    assert await runs.find_by_request_id(job.request_id) is None
    created = await runs.get_or_create(job)
    assert await runs.find_by_request_id(job.request_id) == created
    with factory() as session, session.begin():
        session.execute(update(MeetingRunRecord).values(status="TERMINAL"))
    with pytest.raises(ValueError):
        await runs.find_by_id(job.run_id)


async def test_본문_손상을_결과_없음으로_숨기지_않습니다(
    database: TransactionRunner, factory: Any, job: MeetingAnalysisJobDto
) -> None:
    runs = MeetingAnalysisRunDao(database)
    await runs.get_or_create(job)
    await runs.update(job.run_id, claim(OWNER, LEASE))
    await runs.update_region(
        job.run_id,
        OWNER,
        AnalysisRegion.RELATIONS,
        RegionSuccessDto(Tsid(902), RelationResultDto()),
    )
    with factory() as session, session.begin():
        session.execute(
            text(
                "UPDATE meeting_analysis_runs SET results = jsonb_set(results, '{RELATIONS,body}', CAST(:body AS jsonb))"
            ),
            {"body": json.dumps("broken")},
        )
    with pytest.raises(ValueError, match="무결성"):
        await runs.find_by_id(job.run_id)


async def test_보관_실패는_전파하고_부분_결과는_남지_않습니다(
    database: TransactionRunner, factory: Any, job: MeetingAnalysisJobDto
) -> None:
    runs = MeetingAnalysisRunDao(database)
    await runs.get_or_create(job)
    before = await runs.update(job.run_id, claim(OWNER, LEASE))
    engine = database.engine

    def fail(*args: Any) -> None:
        if args[2].startswith("UPDATE"):
            raise RuntimeError("storage failure")

    event.listen(engine, "before_cursor_execute", fail)
    try:
        with pytest.raises(RuntimeError, match="storage failure"):
            await runs.update_region(
                job.run_id,
                OWNER,
                AnalysisRegion.RELATIONS,
                RegionFailureDto("FAILED", "실패했습니다."),
            )
    finally:
        event.remove(engine, "before_cursor_execute", fail)
    assert await runs.find_by_id(job.run_id) == before


async def test_천_실행에서_단건_조회_계획과_예산을_확인합니다(
    database: TransactionRunner, factory: Any, job: MeetingAnalysisJobDto
) -> None:
    runs = MeetingAnalysisRunDao(database)
    saved = await runs.get_or_create(job)
    with factory() as session, session.begin():
        session.execute(
            insert(MeetingRunRecord),
            [
                {
                    "request_id": str(Tsid(10000 + i)),
                    "run_id": str(Tsid(20000 + i)),
                    "input_version": job.input_version,
                    "requested": sorted(job.requested),
                    "callback_url": job.callback.url,
                    "snapshot": saved.snapshot,
                    "status": "ACCEPTED",
                    "results": {},
                }
                for i in range(999)
            ],
        )
        session.execute(text("ANALYZE meeting_analysis_runs"))
        plan = session.scalar(
            text(
                "EXPLAIN (ANALYZE, FORMAT JSON) SELECT * FROM meeting_analysis_runs WHERE run_id = :run"
            ),
            {"run": str(job.run_id)},
        )
    started = time.monotonic()
    assert await runs.find_by_id(job.run_id) == saved and time.monotonic() - started < 1.0
    print(json.dumps(plan, ensure_ascii=False))


async def test_동시_영역_보관은_서로를_덮지_않고_종결합니다(
    database: TransactionRunner, factory: Any, job: MeetingAnalysisJobDto
) -> None:
    runs = MeetingAnalysisRunDao(database)
    await runs.get_or_create(job)
    await runs.update(job.run_id, claim(OWNER, LEASE))
    writes = await asyncio.gather(
        *(
            runs.update_region(
                job.run_id, OWNER, region, RegionFailureDto("FAILED", "실패했습니다.")
            )
            for region in job.requested
        )
    )
    saved = await runs.find_by_id(job.run_id)
    assert saved == next(item for item in writes if item.status is MeetingRunStatus.TERMINAL)
    assert saved is not None and (saved.status, {r.region for r in saved.results}) == (
        MeetingRunStatus.TERMINAL,
        set(job.requested),
    )


async def test_미요청_영역은_거절하고_새_요청은_별도_실행으로_남습니다(
    database: TransactionRunner, factory: Any, job: MeetingAnalysisJobDto
) -> None:
    runs = MeetingAnalysisRunDao(database)
    job = replace(job, requested=frozenset({AnalysisRegion.RELATIONS}))
    await runs.get_or_create(job)
    await runs.update(job.run_id, claim(OWNER, LEASE))
    with pytest.raises(MeetingRunConflictError):
        await runs.update_region(
            job.run_id,
            OWNER,
            AnalysisRegion.EVALUATION,
            RegionFailureDto("FAILED", "실패했습니다."),
        )
    terminal = await runs.update_region(
        job.run_id, OWNER, AnalysisRegion.RELATIONS, RegionFailureDto("FAILED", "실패했습니다.")
    )
    fresh = await runs.get_or_create(replace(job, request_id=new_tsid(), run_id=new_tsid()))
    assert (
        fresh.run_id != terminal.run_id
        and fresh.results == ()
        and await runs.find_by_id(job.run_id) == terminal
    )


async def test_지운_노트의_분석_요청은_받지_않고_행도_만들지_않습니다(
    database: TransactionRunner, factory: Any, job: MeetingAnalysisJobDto
) -> None:
    """삭제 전에 보낸 요청이 NOTE_DELETED 뒤에 도착한 판입니다. 받으면 행이 영구히 남습니다."""
    note = {"n": str(job.inputs.note_id)}
    with factory() as session, session.begin():
        session.execute(
            text(
                "INSERT INTO deleted_notes (note_id, deleted_at, purged_at)"
                " VALUES (:n, now(), now())"
            ),
            note,
        )
    try:
        with pytest.raises(MeetingNoteDeletedError):
            await MeetingAnalysisRunDao(database).get_or_create(job)
        with factory() as session:
            count = session.scalar(text("SELECT count(*) FROM meeting_analysis_runs"))
        assert count == 0
    finally:
        with factory() as session, session.begin():
            session.execute(text("DELETE FROM deleted_notes WHERE note_id = :n"), note)


async def test_요청_목록이_잘린_노트_삭제는_실제_접수가_남긴_보관본에서_회의를_찾아_지웁니다(
    database: TransactionRunner, factory: Any, job: MeetingAnalysisJobDto
) -> None:
    """정리 시험의 손으로 쓴 보관본이 아니라 접수가 실제로 쓴 모양을 풉니다. 모양이 갈리면 행이 영구히 남습니다."""
    await MeetingAnalysisRunDao(database).get_or_create(job)
    note = job.inputs.note_id
    try:
        await DeletedNoteDao(database).delete_by_note(
            NoteDeletionDto(note, datetime.now(UTC), None)
        )
        assert await MeetingAnalysisRunDao(database).find_by_id(job.run_id) is None
    finally:
        with factory() as session, session.begin():
            session.execute(text("DELETE FROM deleted_notes WHERE note_id = :n"), {"n": str(note)})


async def test_소유자의_갱신은_DB_시계로_담당_기한만_늘립니다(
    database: TransactionRunner, job: MeetingAnalysisJobDto
) -> None:
    runs = MeetingAnalysisRunDao(database)
    await runs.get_or_create(job)
    claimed = await runs.update(job.run_id, claim(OWNER, 1.0))
    await runs.renew_claim(job.run_id, OWNER, LEASE)
    renewed = await runs.find_by_id(job.run_id)
    assert renewed is not None and renewed == replace(claimed, claimed_until=renewed.claimed_until)
    assert claimed.claimed_until is not None and renewed.claimed_until is not None
    assert renewed.claimed_until > claimed.claimed_until


async def test_넘겨받힌_실행의_갱신은_충돌입니다(
    database: TransactionRunner, job: MeetingAnalysisJobDto
) -> None:
    runs = MeetingAnalysisRunDao(database)
    await runs.get_or_create(job)
    await runs.update(job.run_id, claim(OWNER, LEASE))
    with pytest.raises(MeetingRunConflictError):
        await runs.renew_claim(job.run_id, Tsid(999), LEASE)


async def test_자기가_종결한_실행의_갱신은_아무것도_바꾸지_않습니다(
    database: TransactionRunner, job: MeetingAnalysisJobDto
) -> None:
    runs = MeetingAnalysisRunDao(database)
    await runs.get_or_create(job)
    await runs.update(job.run_id, claim(OWNER, LEASE))
    stopped = await runs.update(job.run_id, interrupt(OWNER))
    await runs.renew_claim(job.run_id, OWNER, LEASE)
    assert await runs.find_by_id(job.run_id) == stopped
