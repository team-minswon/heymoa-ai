"""제품 회의 간 연결(`LangGraphMeetingLinker`)을 실험 표본에 그대로 돌려 실험 기준선과 같은 자로 잽니다(APP-827 12단계).

    MEETING_LINKS_JUDGE=v3 uv run python -m benchmarks.meeting_links.replay --tag product --meetings 15

회의마다 같은 묶음의 앞선 회의 전부를 `prior_notes` 로 싣고, 이번 안건은 실험이 남긴 제품 요약 섹션으로 둡니다.
모델은 제품 정책 그대로(게이트웨이, `HEYMOA_EXPERIMENT_KEY`)이고 유료입니다. 채점은 실험 판정자(v3 다수결)이고,
기준선은 같은 회의·같은 데이터에 실험 구현(`linking._link_meeting`, Codex 구독 luna medium)을 함께 돌린 것입니다.
지난 회차 기록과 맞대지 않는 것은 그 뒤 명제가 다시 만들어져 id 가 달라졌기 때문입니다. 결과는 `EXPERIMENT_HOME/runs/` 에 남습니다.
"""

import argparse
import asyncio
import json
import os
import time
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.outputs import LLMResult

from benchmarks.meeting_links.codex import CodexRegistry
from benchmarks.meeting_links.data import EXPERIMENT_HOME, Meeting, Series, load_all, split_of
from benchmarks.meeting_links.judge import judge_links_majority
from benchmarks.meeting_links.linking import _link_meeting, load_prompts
from benchmarks.meeting_links.propositions import past_items
from benchmarks.meeting_links.report import summarize
from benchmarks.meeting_links.run import _row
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
from heymoa.application.dto.meeting_analysis.meeting_links import (
    PriorAgendaDto,
    PriorEvidenceDto,
    PriorNoteDto,
    PriorProposalDto,
)
from heymoa.application.dto.meeting_analysis.settled_agendas import (
    Agendas,
    AgendaSegment,
    ProposalTimeline,
)
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.domain.value_objects.change import CitationRole
from heymoa.domain.value_objects.live_dispatch import ApplyStatus
from heymoa.domain.value_objects.proposal import ProposalKind, ProposalStatus
from heymoa.infrastructure.agent.analysis.link_graph import LangGraphMeetingLinker
from heymoa.infrastructure.agent.analysis.meeting import LangChainMeetingGenerator
from heymoa.infrastructure.llm.embeddings import GatewayTextEmbedder, build_embeddings
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.usage import normalize
from heymoa.infrastructure.policies.loading import load_policies

_GATEWAY = "https://openrouter.ai/api/v1"
_FATE_LABEL = {"SUPERSEDES": "대체", "CANCELS": "취소", "COMPLETES": "완료", "RESOLVES": "해결"}
"""제품 kind → 실험 판정자의 관계 이름입니다. 화면에 내는 강한 관계 넷뿐입니다."""
_STRONG = frozenset(_FATE_LABEL.values())
_EVIDENCE_LINES = 3
_SPEAKERLESS = False
"""명령줄 `--speakerless` 가 켭니다. 회의마다 입력을 만드는 함수 여럿이 함께 읽습니다."""


class _Tokens(BaseCallbackHandler):
    """프롬프트마다 호출 수와 입력·출력 토큰을 셉니다."""

    run_inline = True

    def __init__(self) -> None:
        self.by_call: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        self._prompts: dict[UUID, str] = {}

    def on_chat_model_start(
        self, serialized: Any, messages: Any, *, run_id: UUID, metadata: Any = None, **kwargs: Any
    ) -> None:
        self._prompts[run_id] = str((metadata or {}).get("prompt") or "none")

    def on_llm_end(self, response: LLMResult, *, run_id: UUID, **kwargs: Any) -> None:
        generation = response.generations[0][0] if response.generations[0] else None
        message = getattr(generation, "message", None)
        counted = normalize(getattr(message, "usage_metadata", None))
        mine = self.by_call[self._prompts.pop(run_id, "none")]
        mine["calls"] += 1
        mine["input"] += counted.input_tokens
        mine["output"] += counted.output_tokens


async def main() -> None:
    args = _args()
    global _SPEAKERLESS  # noqa: PLW0603 — 실행 하나의 조건입니다
    _SPEAKERLESS = args.speakerless
    targets = _targets(args.meetings)
    policies = load_policies()
    key = os.environ["HEYMOA_EXPERIMENT_KEY"]
    tokens = _Tokens()
    generator = LangChainMeetingGenerator(
        policies.meeting_analysis,
        ModelRegistry(
            key,
            _GATEWAY,
            timeout_seconds=policies.gateway.request_timeout_seconds,
            providers=policies.gateway.allowed_providers,
            callbacks=(tokens,),
        ),
        StaticPrompts(policies.prompt_fallbacks),
    )
    embeddings = build_embeddings(
        policies.gateway.embedding, key, _GATEWAY, policies.gateway.allowed_providers
    )
    linker = LangGraphMeetingLinker(
        generator,
        GatewayTextEmbedder(embeddings),
        policies.meeting_analysis.meeting_links,
        policies.meeting_analysis.agenda_summary.max_concurrency,
    )
    started = time.monotonic()
    gate = asyncio.Semaphore(args.concurrency)
    results = await asyncio.gather(*(_run(linker, s, i, gate) for s, i in targets))
    elapsed = time.monotonic() - started
    rows = [row for result in results for row in result["rows"]]
    meetings = {m.inputs.meeting_id: m for s, _ in targets for m in s.meetings}
    ids = {s.meetings[i].inputs.meeting_id for s, i in targets}
    baseline = [] if args.no_baseline else await _baseline(targets, args.concurrency)
    graded = await judge_links_majority(
        [*rows, *baseline], meetings, asyncio.Semaphore(args.judge_concurrency), votes=3
    )
    for row in [*rows, *baseline]:
        row.update(graded.get(row["key"], {}))
    out = EXPERIMENT_HOME / "runs" / f"{time.strftime('%Y%m%d-%H%M%S')}-{args.tag}"
    out.mkdir(parents=True)
    report = {
        "meetings": sorted(ids),
        "elapsed_seconds": round(elapsed, 1),
        "seconds_per_meeting": [r["seconds"] for r in results],
        "tokens": {k: dict(v) for k, v in tokens.by_call.items()},
        "agenda_links": sum(r["agenda_links"] for r in results),
        "product": summarize(rows, {"student": [r["calls"] for r in results]}, elapsed)["summary"],
        "baseline": summarize(baseline, {}, 0)["summary"],
    }
    (out / "links.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows))
    (out / "baseline.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in baseline)
    )
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(out)
    print(json.dumps(report, ensure_ascii=False, indent=2)[:6000])


def _targets(count: int) -> list[tuple[Series, int]]:
    """조정용 AMI 묶음에서 앞선 회의가 많은 뒤쪽 회의부터 고릅니다. 묶음마다 하나씩 돌아가며 채웁니다."""
    series = [s for s in load_all() if s.source == "ami" and split_of(s.id) == "tune"]
    picks: list[tuple[Series, int]] = []
    for depth in range(1, 4):
        for s in series:
            index = len(s.meetings) - depth
            if index >= 1 and len(picks) < count:
                picks.append((s, index))
    return picks


async def _run(
    linker: LangGraphMeetingLinker, series: Series, index: int, gate: asyncio.Semaphore
) -> dict[str, Any]:
    async with gate:
        meeting = series.meetings[index]
        inputs = _inputs(series, index)
        started = time.monotonic()
        analysis, agenda = await asyncio.gather(
            linker.analyze_meetings(inputs, Tsid(index)),
            linker.link_agendas(inputs, _agendas(meeting, inputs), Tsid(index)),
        )
        seconds = round(time.monotonic() - started, 1)
    past = {p.id: (m, p) for m in series.meetings[:index] for p in m.inputs.proposals}
    here = {p.id: p for p in meeting.inputs.proposals}
    rows = []
    for link in analysis.links:
        source = here[str(link.source.id)]
        target_meeting, target = past[str(link.target.id)]
        rows.append(
            {
                "role": "student",
                "key": f"{meeting.inputs.meeting_id}|{source.id}|{target.id}|{_FATE_LABEL[link.fate.value]}",
                "meeting": meeting.inputs.meeting_id,
                "proposal": source.id,
                "kind": source.kind,
                "text": source.content,
                "evidence": list(link.evidence_sequences),
                "past": target.id,
                "past_meeting": target_meeting.inputs.meeting_id,
                "past_kind": target.kind,
                "past_text": target.content,
                "past_date": target_meeting.date,
                "past_evidence": list(target.sequences),
                "fate": _FATE_LABEL[link.fate.value],
                "reason": link.reason,
                "answers": {},
                "kept": True,
                "dropped_by": [],
                "source": series.source,
            }
        )
    return {"rows": rows, "calls": 0, "seconds": seconds, "agenda_links": len(agenda)}


def _inputs(series: Series, index: int) -> MeetingInputDto:
    meeting = series.meetings[index]
    utterances = _utterances(meeting, index)
    return MeetingInputDto(
        note_id=Tsid(1000 + index),
        project_id=Tsid(2),
        read=SourceReadDto(
            utterances[-1].sequence,
            True,
            True,
            (AppliedRangeDto(Tsid(3), 1, utterances[-1].sequence, ApplyStatus.APPLIED),),
        ),
        proposals=tuple(_proposal(p, index) for p in meeting.inputs.proposals),
        utterances=utterances,
        speakers=tuple(MeetingSpeakerDto(s, s) for s in {u.speaker_id for u in utterances} if s),
        analysis_date=_started(index).date(),
        approval_version=0,
        participants=(),
        agendas=(),
        prior_notes=tuple(
            _prior(past, i) for i, past in reversed(list(enumerate(series.meetings[:index])))
        ),
    )


def _utterances(meeting: Meeting, index: int) -> tuple[MeetingUtteranceDto, ...]:
    """`--speakerless` 면 운영 요청 A 처럼 이번 회의 발화에 화자가 없습니다. 앞선 회의는 화자가 그대로입니다."""
    return tuple(
        MeetingUtteranceDto(
            _segment(index, u.sequence),
            u.sequence,
            u.text,
            None if _SPEAKERLESS else u.speaker,
            u.sequence * 1000,
        )
        for u in meeting.inputs.utterances
        if u.text.strip()
    )


def _proposal(proposal: Any, index: int) -> MeetingProposalDto:
    return MeetingProposalDto(
        ProposalReferenceDto(parse_tsid(proposal.id), 1),
        ProposalKind(proposal.kind),
        proposal.content,
        ProposalStatus.OPEN,
        None,
        tuple(
            OriginalCitationDto(_segment(index, s), CitationRole.SUPPORTS)
            for s in proposal.sequences
        ),
    )


def _prior(meeting: Meeting, index: int) -> PriorNoteDto:
    text = {u.sequence: u for u in meeting.inputs.utterances}
    return PriorNoteDto(
        Tsid(1000 + index),
        _started(index),
        tuple(MeetingSpeakerDto(s, s) for s in {u.speaker for u in text.values()} if s),
        tuple(
            PriorAgendaDto(
                Tsid(5000 + index * 100 + n),
                section.title,
                False,
                tuple(parse_tsid(m) for m in section.members),
                (),
                (),
                (),
            )
            for n, section in enumerate(meeting.sections)
        ),
        tuple(
            PriorProposalDto(
                ProposalReferenceDto(parse_tsid(p.id), 1),
                ProposalKind(p.kind),
                p.content,
                ProposalStatus.OPEN,
                tuple(
                    PriorEvidenceDto(s, text[s].speaker, text[s].text)
                    for s in p.sequences[:_EVIDENCE_LINES]
                    if s in text
                ),
            )
            for p in meeting.inputs.proposals
        ),
    )


def _agendas(meeting: Meeting, inputs: MeetingInputDto) -> Agendas:
    timeline = ProposalTimeline.of(inputs)
    known = {str(p.reference.id): p.reference for p in inputs.proposals}
    segments = tuple(
        AgendaSegment(
            section.title,
            None,
            f"new-{n}",
            False,
            tuple(known[m] for m in section.members if m in known),
        )
        for n, section in enumerate(meeting.sections, start=1)
    )
    return Agendas(segments, {p.reference: p for p in inputs.proposals}, timeline)


async def _baseline(targets: list[tuple[Series, int]], concurrency: int) -> list[dict[str, Any]]:
    """같은 회의에 실험 구현을 돌려 강한 관계로 남긴 연결입니다(Codex 구독이라 과금이 없습니다)."""
    model = CodexRegistry("gpt-6-luna", "medium").chat_model(None)
    prompts, gate = load_prompts(), asyncio.Semaphore(concurrency)

    async def one(series: Series, index: int) -> list[dict[str, Any]]:
        by_id = {m.inputs.meeting_id: m for m in series.meetings}
        pool = [i for m in series.meetings[:index] for i in past_items(m.inputs, m.date)]
        result = await _link_meeting(model, series.meetings[index], pool, by_id, prompts, gate)
        return [
            {**_row("student", link), "source": series.source}
            for link in result.links
            if link.kept and link.fate in _STRONG
        ]

    return [row for rows in await asyncio.gather(*(one(s, i) for s, i in targets)) for row in rows]


def _segment(index: int, sequence: int) -> Tsid:
    return Tsid(10_000_000 * (index + 1) + sequence)


def _started(index: int) -> datetime:
    return datetime.combine(date(2000, 1, 1), datetime.min.time(), UTC) + timedelta(days=index)


def _args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tag", required=True)
    parser.add_argument("--meetings", type=int, default=15)
    parser.add_argument(
        "--speakerless", action="store_true", help="이번 회의 발화의 화자를 지웁니다"
    )
    parser.add_argument(
        "--no-baseline", action="store_true", help="실험 구현 기준선을 돌리지 않습니다"
    )
    parser.add_argument("--concurrency", type=int, default=5)
    parser.add_argument("--judge-concurrency", type=int, default=3)
    return parser.parse_args()


if __name__ == "__main__":
    asyncio.run(main())
