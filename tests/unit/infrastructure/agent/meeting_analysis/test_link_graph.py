"""회의 간 연결 그래프입니다. 호출 하나가 실패하면 그 호출의 연결만 빠지고, 실패한 자리를 셉니다."""

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime

import httpx
import pytest

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.meeting_links import (
    AgendaLinkDraftDto,
    AgendaLinkInputDto,
    LinkAnswerDraftDto,
    LinkCandidateInputDto,
    LinkHypothesisDraftDto,
    LinkVerifyInputDto,
    PriorAgendaDto,
    PriorNoteDto,
    PriorProposalDto,
)
from heymoa.application.dto.meeting_analysis.relation_pairs import RelationPairsDto
from heymoa.application.dto.meeting_analysis.settled_agendas import (
    Agendas,
    AgendaSegment,
    ProposalTimeline,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.meeting_analysis import MeetingModelBlockedError
from heymoa.application.policies.gateway import EmbeddingSpec
from heymoa.domain.value_objects.proposals.proposal import ProposalKind, ProposalStatus
from heymoa.infrastructure.agent.analysis.link_graph import LangGraphMeetingLinker
from heymoa.infrastructure.llm.embeddings import GatewayTextEmbedder, build_embeddings
from heymoa.infrastructure.policies.loading import load_policies

POLICY = load_policies().meeting_analysis.meeting_links


class FailingJudge:
    """모든 판정 호출이 실패합니다."""

    async def judge_pairs(
        self, inputs: RelationPairsDto, run_id: Tsid
    ) -> tuple[LinkAnswerDraftDto, ...]:
        raise RuntimeError("쌍 판정 실패")

    async def propose_links(
        self, inputs: LinkCandidateInputDto, run_id: Tsid
    ) -> tuple[LinkHypothesisDraftDto, ...]:
        raise RuntimeError("후보 호출 실패")

    async def verify_links(
        self, inputs: LinkVerifyInputDto, run_id: Tsid
    ) -> tuple[LinkAnswerDraftDto, ...]:
        raise RuntimeError("검증 호출 실패")

    async def link_agendas(
        self, inputs: AgendaLinkInputDto, run_id: Tsid
    ) -> tuple[AgendaLinkDraftDto, ...]:
        raise RuntimeError("안건 판정 실패")


class Embedder:
    def __init__(self, *, fails: bool = False) -> None:
        self._fails = fails

    async def embed_texts(self, texts: Sequence[str]) -> tuple[tuple[float, ...], ...]:
        if self._fails:
            raise RuntimeError("임베딩 실패")
        return tuple((1.0, 0.0) for _ in texts)


def _with_prior(meeting: MeetingInputDto) -> MeetingInputDto:
    """이번 명제와 같은 글을 앞선 노트의 결정으로 두어 후보가 반드시 생깁니다."""
    proposals = tuple(
        PriorProposalDto(
            replace(p.reference, id=Tsid(900 + n)),
            ProposalKind.DECISION,
            p.content,
            ProposalStatus.OPEN,
            (),
        )
        for n, p in enumerate(meeting.current_items)
    )
    agenda = PriorAgendaDto(Tsid(950), "지난 안건", False, (proposals[0].reference.id,), (), (), ())
    note = PriorNoteDto(Tsid(970), datetime(2026, 10, 1, tzinfo=UTC), (), (agenda,), proposals)
    return replace(meeting, prior_notes=(note,))


def _agendas(inputs: MeetingInputDto) -> Agendas:
    timeline = ProposalTimeline.of(inputs)
    members = tuple(p.reference for p in timeline.ordered)
    segment = AgendaSegment("이번 안건", None, "a-1", False, members)
    return Agendas((segment,), {p.reference: p for p in timeline.ordered}, timeline)


def _linker(stages: list[str], *, embed_fails: bool = False) -> LangGraphMeetingLinker:
    return LangGraphMeetingLinker(
        FailingJudge(), Embedder(fails=embed_fails), POLICY, 4, report_failure=stages.append
    )


async def test_후보_호출이_실패하면_연결_없이_끝나고_실패를_셉니다(
    structured_meeting: MeetingInputDto,
) -> None:
    stages: list[str] = []
    result = await _linker(stages).analyze_meetings(_with_prior(structured_meeting), Tsid(1))
    assert (result.links, set(stages)) == ((), {"link_candidate", "relation_pairs"})


async def test_임베딩이_실패하면_안건_이어짐_없이_끝나고_실패를_셉니다(
    structured_meeting: MeetingInputDto,
) -> None:
    stages: list[str] = []
    inputs = _with_prior(structured_meeting)
    links = await _linker(stages, embed_fails=True).link_agendas(inputs, _agendas(inputs), Tsid(1))
    assert (links, stages) == ((), ["agenda_embedding"])


async def test_안건_판정이_실패하면_이어짐_없이_끝나고_실패를_셉니다(
    structured_meeting: MeetingInputDto,
) -> None:
    stages: list[str] = []
    inputs = _with_prior(structured_meeting)
    links = await _linker(stages).link_agendas(inputs, _agendas(inputs), Tsid(1))
    assert (links, stages) == ((), ["agenda_link"])


async def test_안팎_관계가_동시에_차단돼도_차단_오류를_보존합니다(
    structured_meeting: MeetingInputDto,
) -> None:
    barrier = asyncio.Barrier(2)

    class BlockedJudge(FailingJudge):
        async def judge_pairs(
            self, inputs: RelationPairsDto, run_id: Tsid
        ) -> tuple[LinkAnswerDraftDto, ...]:
            await barrier.wait()
            raise MeetingModelBlockedError("provider 차단")

        async def propose_links(
            self, inputs: LinkCandidateInputDto, run_id: Tsid
        ) -> tuple[LinkHypothesisDraftDto, ...]:
            await barrier.wait()
            raise MeetingModelBlockedError("provider 차단")

    linker = LangGraphMeetingLinker(BlockedJudge(), Embedder(), POLICY, 4)
    async with asyncio.timeout(2):
        with pytest.raises(MeetingModelBlockedError):
            await linker.analyze_meetings(_with_prior(structured_meeting), Tsid(1))


async def test_임베딩의_HTTP_차단은_빈_연결로_삼키지_않고_알립니다(
    structured_meeting: MeetingInputDto, caplog: pytest.LogCaptureFixture
) -> None:
    calls = 0

    def blocked(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            400, json={"error": {"code": "content_filter", "message": "private-input"}}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(blocked)) as client:
        embeddings = build_embeddings(
            EmbeddingSpec(
                model="openai/text-embedding-3-small", timeout_seconds=2, max_chunk_size=500
            ),
            "test",
            "http://gateway.test/v1",
            ("openai",),
            http_async_client=client,
        )
        linker = LangGraphMeetingLinker(FailingJudge(), GatewayTextEmbedder(embeddings), POLICY, 4)
        inputs = _with_prior(structured_meeting)
        with pytest.raises(MeetingModelBlockedError):
            await linker.link_agendas(inputs, _agendas(inputs), Tsid(1))
    errors = [record for record in caplog.records if record.levelno == logging.ERROR]
    assert (
        calls,
        len(errors),
        "error_type=MODERATION_BLOCKED" in errors[0].getMessage(),
        "private-input" in caplog.text,
    ) == (1, 1, True, False)
