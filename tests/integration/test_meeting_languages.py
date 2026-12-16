"""실행 원장이 요청 언어를 생성 작업까지 넘기는지 실제 DB로 확인합니다."""

from dataclasses import replace
from typing import Any

from heymoa.application.identifiers.tsid import new_tsid
from heymoa.application.services.meeting_analysis.meeting_execution_service import (
    MeetingExecutionService,
)
from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.agent.languages import ByLanguageMeetingGeneration
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.runs.meeting_analysis_run_dao import MeetingAnalysisRunDao
from heymoa.infrastructure.persistence.runs.meeting_archive import input_version
from tests.doubles.ports import idle_indexing
from tests.factories.policies import RUN_LEASE
from tests.integration import test_meeting_execution as execution

factory = execution.factory
database = execution.database
meeting = execution.meeting
job = execution.job
request_body = execution.request_body


async def test_영어_요청은_입력_버전을_바꾸지_않고_영어_생성을_선택합니다(
    database: TransactionRunner, request_body: Any
) -> None:
    ko, en = execution.Generation(), execution.Generation()
    runs = MeetingAnalysisRunDao(database)
    notifier = execution.Notifier(runs)
    service = MeetingExecutionService(
        runs,
        ByLanguageMeetingGeneration({Language.KO: ko, Language.EN: en}),
        notifier,
        identifier_factory=new_tsid,
        input_version_factory=input_version,
        indexing=idle_indexing(),
        indexing_timeout_seconds=1,
        lease_seconds=RUN_LEASE,
    )
    english = replace(request_body, language=Language.EN)
    result = await service.execute(english)
    assert (ko.calls, len(en.calls) > 0, result.input_version) == (
        [],
        True,
        input_version(request_body.inputs),
    )
