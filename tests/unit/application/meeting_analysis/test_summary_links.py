from dataclasses import replace

import anyio
from tests.unit.application.meeting_analysis.test_generation import (
    Linker,
    StoredAgendas,
    _linked,
)
from tests.unit.application.meeting_analysis.test_generation import (
    job as job,
)

from heymoa.application.dto.meeting_analysis.agenda import AgendaSummaryDto
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJobDto
from heymoa.application.dto.meeting_analysis.meeting_links import AgendaLinkDto
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    RegionSuccessDto,
    RelationResultDto,
)
from heymoa.application.dto.meeting_analysis.settled_agendas import Agendas, SettledAgendas
from heymoa.application.dto.meeting_analysis.summary import SummaryResultDto
from heymoa.application.identifiers.tsid import Tsid


async def test_요약만_요청해도_안건_이어짐을_보냅니다(job: MeetingAnalysisJobDto) -> None:
    linker = Linker()
    only_summary = replace(job, requested=frozenset({AnalysisRegion.SUMMARY}))
    results = dict([item async for item in _linked(StoredAgendas(), linker).generate(only_summary)])
    summary = results[AnalysisRegion.SUMMARY]

    assert (
        isinstance(summary, RegionSuccessDto)
        and isinstance(summary.result, SummaryResultDto)
        and bool(summary.result.agenda_links),
        len(linker.agendas),
    ) == (True, 1)


async def test_요약_글과_안건_연결은_서로의_완료를_기다리지_않습니다(
    job: MeetingAnalysisJobDto,
) -> None:
    link_started = anyio.Event()
    prose_started = anyio.Event()

    class Prose(StoredAgendas):
        async def summarize_agendas(
            self,
            inputs: MeetingInputDto,
            run_id: Tsid,
            settled: SettledAgendas | None = None,
        ) -> AgendaSummaryDto:
            prose_started.set()
            await link_started.wait()
            return await super().summarize_agendas(inputs, run_id, settled)

    class Links(Linker):
        async def link_agendas(
            self,
            inputs: MeetingInputDto,
            agendas: Agendas,
            run_id: Tsid,
        ) -> tuple[AgendaLinkDto, ...]:
            link_started.set()
            await prose_started.wait()
            return await super().link_agendas(inputs, agendas, run_id)

    with anyio.fail_after(2):
        results = dict([item async for item in _linked(Prose(), Links()).generate(job)])

    assert isinstance(results[AnalysisRegion.SUMMARY], RegionSuccessDto)


async def test_안건_연결_실패가_요약_글을_실패로_바꾸지_않습니다(
    job: MeetingAnalysisJobDto,
) -> None:
    class FailingLinks(Linker):
        async def link_agendas(
            self,
            inputs: MeetingInputDto,
            agendas: Agendas,
            run_id: Tsid,
        ) -> tuple[AgendaLinkDto, ...]:
            raise RuntimeError("연결 실패")

    results = dict([item async for item in _linked(StoredAgendas(), FailingLinks()).generate(job)])
    summary = results[AnalysisRegion.SUMMARY]

    assert (
        isinstance(summary, RegionSuccessDto)
        and isinstance(summary.result, SummaryResultDto)
        and summary.result.agenda_links,
    ) == ((),)


async def test_새_관계_결과의_옛_안건_연결_칸은_비웁니다(job: MeetingAnalysisJobDto) -> None:
    results = dict([item async for item in _linked(StoredAgendas(), Linker()).generate(job)])
    relations = results[AnalysisRegion.RELATIONS]

    assert (
        isinstance(relations, RegionSuccessDto)
        and isinstance(relations.result, RelationResultDto)
        and relations.result.agenda_links,
    ) == ((),)
