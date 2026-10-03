import time
from typing import Any

from sqlalchemy import insert, text

from heymoa.application.dto.project_analysis.job import ProjectAnalysisJobDto
from heymoa.application.identifiers.tsid import new_tsid
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.runs.project_analysis_run_dao import ProjectAnalysisRunDao
from heymoa.infrastructure.persistence.runs.records import ProjectRunRecord
from tests.integration import test_project_analysis_runs as storage

factory = storage.factory
database = storage.database
job = storage.job
inputs = storage.inputs
snapshot = storage.snapshot


async def test_만개_실행에서_식별자_조회는_기존_고유_인덱스로_끝납니다(
    database: TransactionRunner,
    factory: Any,
    job: ProjectAnalysisJobDto,
) -> None:
    run = await ProjectAnalysisRunDao(database).get_or_create(job)
    rows = [
        {
            "request_id": str(new_tsid()),
            "run_id": str(new_tsid()),
            "input_version": run.input_version,
            "purpose": run.purpose.value,
            "callback_url": run.callback_url,
            "snapshot": run.snapshot,
            "status": "ACCEPTED",
            "owner": None,
            "result": None,
        }
        for _ in range(9999)
    ]
    with factory() as session, session.begin():
        session.execute(insert(ProjectRunRecord), rows)
        session.execute(text("ANALYZE project_analysis_runs"))
    with factory() as session:
        queries = (
            (
                "EXPLAIN (ANALYZE, FORMAT JSON) SELECT * FROM project_analysis_runs WHERE request_id = :value",
                run.request_id,
            ),
            (
                "EXPLAIN (ANALYZE, FORMAT JSON) SELECT * FROM project_analysis_runs WHERE run_id = :value",
                run.run_id,
            ),
        )
        for query, value in queries:
            started = time.monotonic()
            result = session.scalar(
                text(query),
                {"value": str(value)},
            )
            elapsed = time.monotonic() - started
            assert result[0]["Plan"]["Node Type"] == "Index Scan"
            assert result[0]["Plan"]["Actual Rows"] == 1 and elapsed < 1
            print(f"lookup: {elapsed:.4f}s, {result[0]['Plan']['Index Name']}")
