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
from heymoa.application.dto.meeting_analysis.meeting_links import AgendaLinkDto, MeetingLinkDto
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    RegionSuccessDto,
    RelationResultDto,
)
from heymoa.application.dto.meeting_analysis.settled_agendas import Agendas, SettledAgendas
from heymoa.application.dto.meeting_analysis.summary import SummaryResultDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.relations.meeting_link import LinkFate


async def test_첫_회의의_명제_관계도_생성해서_conflicts로_보냅니다(
    job: MeetingAnalysisJobDto,
) -> None:
    inputs = replace(job.inputs, prior_notes=())
    source = next(p.reference for p in inputs.current_items if p.kind is ProposalKind.DECISION)
    target = next(p.reference for p in inputs.current_items if p.kind is ProposalKind.QUESTION)
    link = MeetingLinkDto(
        source, inputs.note_id, target, LinkFate.RESOLVES, (1,), "전체에 답했습니다."
    )

    class Links(Linker):
        async def link_meetings(
            self, inputs: MeetingInputDto, run_id: Tsid
        ) -> tuple[MeetingLinkDto, ...]:
            return (link,)

    only_relations = replace(job, inputs=inputs, requested=frozenset({AnalysisRegion.RELATIONS}))
    results = dict(
        [item async for item in _linked(StoredAgendas(), Links()).generate(only_relations)]
    )
    result = results[AnalysisRegion.RELATIONS]

    assert (
        isinstance(result, RegionSuccessDto)
        and isinstance(result.result, RelationResultDto)
        and result.result.conflicts == (link,)
    )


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


async def test_관계는_함께_요청한_요약의_안건_확정을_기다리지_않습니다(
    job: MeetingAnalysisJobDto,
) -> None:
    relation_started = anyio.Event()

    class Summary(StoredAgendas):
        async def settle_agendas(self, inputs: MeetingInputDto, run_id: Tsid) -> SettledAgendas:
            await relation_started.wait()
            return await super().settle_agendas(inputs, run_id)

    class Links(Linker):
        async def link_meetings(
            self, inputs: MeetingInputDto, run_id: Tsid
        ) -> tuple[MeetingLinkDto, ...]:
            relation_started.set()
            return ()

    with anyio.fail_after(2):
        results = dict([item async for item in _linked(Summary(), Links()).generate(job)])

    assert (
        set(results),
        all(isinstance(result, RegionSuccessDto) for result in results.values()),
    ) == (
        {AnalysisRegion.SUMMARY, AnalysisRegion.RELATIONS},
        True,
    )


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
