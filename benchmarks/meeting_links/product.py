"""연속 회의 묶음을 제품의 회의 간 연결 경로(`analyze_meeting` 의 RELATIONS)로 돌리고 같은 판정자로 채점합니다.

`run.py` 는 이 실험 폴더의 지시문(`prompts/candidate.md`·`verify.md`)과 자체 흐름으로 돌아, APP-827 이 제품에
넣은 지시문(`meeting/relation-*`)과 후보 검색·검증 흐름을 재지 못합니다. 여기서는 묶음의 둘째 회의부터 앞선
회의를 `prior_notes` 로 실어 제품 그대로 돌리고, 나온 연결을 `run.py` 와 같은 행 모양으로 바꿔 판정합니다.

    uv run python -m benchmarks.meeting_links.product --tag product-base --split tune

결과는 `EXPERIMENT_HOME/runs/<시각>-<tag>/` 에 남습니다.
"""

import argparse
import asyncio
import hashlib
import json
import time
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx

from benchmarks.datasets.loading import SpokenLine, TranscriptSession
from benchmarks.datasets.restore import segment_id_of
from benchmarks.experiment.overrides import apply_overrides
from benchmarks.meeting.cases import MeetingCase, meeting_input_from_session
from benchmarks.meeting.run import analyze_meeting
from benchmarks.meeting_links.data import EXPERIMENT_HOME, Meeting, Series, _load_json, split_of
from benchmarks.meeting_links.judge import judge_links
from benchmarks.meeting_links.report import summarize
from heymoa.application.dto.meeting_analysis.input import (
    MeetingInputDto,
    MeetingProposalDto,
    OriginalCitationDto,
    ProposalReferenceDto,
)
from heymoa.application.dto.meeting_analysis.meeting_links import (
    MeetingLinkDto,
    PriorAgendaDto,
    PriorEvidenceDto,
    PriorNoteDto,
    PriorProposalDto,
)
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    RegionFailureDto,
    RelationResultDto,
)
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.domain.value_objects.proposals.change import CitationRole
from heymoa.domain.value_objects.proposals.proposal import ProposalKind, ProposalStatus
from heymoa.domain.value_objects.relations.meeting_link import LinkFate
from heymoa.domain.value_objects.transcript.speaker_state import SpeakerState
from heymoa.infrastructure.config.settings import LlmSettings
from heymoa.infrastructure.llm.embeddings import GatewayTextEmbedder, build_embeddings
from heymoa.infrastructure.llm.prompts.source import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import load_policies

_FATE_NAMES = {
    LinkFate.SUPERSEDES: "대체",
    LinkFate.CANCELS: "취소",
    LinkFate.COMPLETES: "완료",
    LinkFate.RESOLVES: "해결",
    LinkFate.SUCCEEDS: "승계",
    LinkFate.CONFLICTS_WITH: "충돌",
}
"""제품 관계 이름을 판정자가 읽는 실험 어휘로 옮깁니다."""

_TSID_BITS = 63


def _note_id(meeting_id: str) -> Tsid:
    digest = hashlib.sha256(meeting_id.encode()).digest()
    return Tsid(int.from_bytes(digest[:8], "big") % (1 << _TSID_BITS))


def _session(meeting: Meeting) -> TranscriptSession:
    return TranscriptSession(
        session_id=meeting.inputs.meeting_id,
        dataset="meeting-links-series",
        meeting_type="meeting",
        speaker_state=SpeakerState.LABELED,
        participants=(),
        utterances=tuple(
            SpokenLine(sequence=u.sequence, speaker=u.speaker, text=u.text, finalized_after_ms=0)
            for u in meeting.inputs.utterances
        ),
    )


def _input(meeting: Meeting, prior: list[Meeting]) -> MeetingInputDto:
    mid = meeting.inputs.meeting_id
    proposals = tuple(
        MeetingProposalDto(
            ProposalReferenceDto(parse_tsid(p.id), 1),
            ProposalKind(p.kind),
            p.content,
            ProposalStatus.OPEN,
            None,
            tuple(
                OriginalCitationDto(segment_id_of(mid, seq), CitationRole.SUPPORTS)
                for seq in p.sequences
            ),
        )
        for p in meeting.inputs.proposals
    )
    base = meeting_input_from_session(_session(meeting), proposals)
    return replace(
        base,
        note_id=_note_id(mid),
        analysis_date=date.fromisoformat(meeting.date),
        prior_notes=tuple(_prior(past) for past in prior),
    )


def _prior(past: Meeting) -> PriorNoteDto:
    lines = {u.sequence: u for u in past.inputs.utterances}
    started = datetime.fromisoformat(past.date).replace(tzinfo=UTC)
    return PriorNoteDto(
        note_id=_note_id(past.inputs.meeting_id),
        started_at=started,
        speakers=(),
        agendas=tuple(
            PriorAgendaDto(
                id=_note_id(f"{past.inputs.meeting_id}#{index}"),
                title=section.title,
                completed=True,
                proposal_ids=tuple(parse_tsid(member) for member in section.members),
                description=(),
                conclusions=(),
                open_items=(),
            )
            for index, section in enumerate(past.sections, start=1)
        ),
        proposals=tuple(
            PriorProposalDto(
                ProposalReferenceDto(parse_tsid(p.id), 1),
                ProposalKind(p.kind),
                p.content,
                ProposalStatus.OPEN,
                tuple(
                    PriorEvidenceDto(seq, lines[seq].speaker, lines[seq].text)
                    for seq in p.sequences
                    if seq in lines
                ),
            )
            for p in past.inputs.proposals
        ),
    )


def _rows(
    meeting: Meeting, prior: list[Meeting], links: tuple[MeetingLinkDto, ...]
) -> list[dict[str, Any]]:
    """제품 연결을 `run.py` 의 행 모양으로 옮깁니다. 같은 회의 안 연결은 판정 대상이 아니라 뺍니다."""
    here = {parse_tsid(p.id): p for p in meeting.inputs.proposals}
    notes = {_note_id(past.inputs.meeting_id): past for past in prior}
    rows = []
    for link in links:
        past = notes.get(link.target_note_id) if link.target_note_id is not None else None
        if past is None or not isinstance(link.target, ProposalReferenceDto):
            continue
        source = here[link.source.id]
        target = next(p for p in past.inputs.proposals if parse_tsid(p.id) == link.target.id)
        fate = _FATE_NAMES.get(link.fate, link.fate.value)
        rows.append(
            {
                "role": "student",
                "key": f"{meeting.inputs.meeting_id}|{source.id}|{target.id}|{fate}",
                "meeting": meeting.inputs.meeting_id,
                "proposal": source.id,
                "kind": source.kind,
                "text": source.content,
                "evidence": list(source.sequences),
                "past": target.id,
                "past_meeting": past.inputs.meeting_id,
                "past_kind": target.kind,
                "past_text": target.content,
                "past_date": past.date,
                "past_evidence": list(target.sequences),
                "fate": fate,
                "reason": link.reason,
                "answers": {},
                "kept": True,
                "dropped_by": [],
            }
        )
    return rows


async def _link_series(
    series: Series, run: Any, gate: asyncio.Semaphore
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    rows: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    meetings = list(series.meetings)
    for index, meeting in enumerate(meetings[1:], start=1):
        async with gate:
            try:
                outcomes = await run(_input(meeting, meetings[:index]))
            except Exception as error:  # noqa: BLE001 — 한 회의의 실패를 다음 회의와 격리합니다
                errors.append({"meeting": meeting.inputs.meeting_id, "error": repr(error)})
                continue
        for _region, outcome in outcomes:
            if isinstance(outcome, RegionFailureDto):
                errors.append({"meeting": meeting.inputs.meeting_id, "error": outcome.code})
            elif isinstance(outcome.result, RelationResultDto):
                result = outcome.result
                rows += _rows(meeting, meetings[:index], result.meeting_links + result.conflicts)
    return rows, errors


async def main() -> None:
    args = _args()
    series = [
        s
        for folder in ("series", "series-ops")
        for s in _load_json(EXPERIMENT_HOME / folder)
        if args.split == "all" or split_of(s.id) == args.split
    ]
    if args.sources:
        series = [s for s in series if s.source in args.sources.split(",")]
    series = series[: args.max_series] if args.max_series else series
    meetings = {m.inputs.meeting_id: m for s in series for m in s.meetings}
    policies = load_policies()
    if args.overrides:
        policies = apply_overrides(policies, json.loads(args.overrides.read_text("utf-8")))
    settings = LlmSettings()
    out = EXPERIMENT_HOME / "runs" / f"{time.strftime('%Y%m%d-%H%M%S')}-{args.tag}"
    out.mkdir(parents=True)
    started = time.monotonic()
    async with httpx.AsyncClient(timeout=policies.gateway.request_timeout_seconds) as client:
        models = ModelRegistry(
            settings.api_key.get_secret_value(),
            settings.base_url,
            timeout_seconds=policies.gateway.request_timeout_seconds,
            providers=policies.gateway.allowed_providers,
            http_client=client,
        )
        embedding = policies.gateway.embedding
        embedder = GatewayTextEmbedder(
            build_embeddings(
                embedding,
                settings.api_key.get_secret_value(),
                settings.base_url,
                embedding.providers or policies.gateway.allowed_providers,
                http_async_client=client,
            )
        )
        prompts = StaticPrompts(policies.prompt_fallbacks)

        async def run(inputs: MeetingInputDto) -> Any:
            return await analyze_meeting(
                MeetingCase(inputs, None),
                frozenset({AnalysisRegion.RELATIONS}),
                policies=policies,
                models=models,
                prompts=prompts,
                embedder=embedder,
            )

        gate = asyncio.Semaphore(args.concurrency)
        print(f"{time.strftime('%H:%M:%S')} 제품 연결 시작 · 묶음 {len(series)}", flush=True)
        results = await asyncio.gather(*(_link_series(s, run, gate) for s in series))
    rows = [row for got, _ in results for row in got]
    errors = [error for _, got in results for error in got]
    unique = list({r["key"]: r for r in rows}.values())
    print(
        f"{time.strftime('%H:%M:%S')} 채점 시작 · 연결 {len(unique)} · 실패 {len(errors)}",
        flush=True,
    )
    grades = await judge_links(unique, meetings, asyncio.Semaphore(args.judge_concurrency))
    for row in rows:
        row.update(grades.get(row["key"], {}))
    (out / "links.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows + errors), "utf-8"
    )
    # 제품 경로는 회의별 모델 호출 수를 내주지 않아 호출 지표는 비워 둡니다.
    report = summarize(rows, {}, time.monotonic() - started)
    (out / "summary.json").write_text(
        json.dumps(report["summary"] | {"errors": errors}, ensure_ascii=False, indent=2), "utf-8"
    )
    (out / "report.md").write_text(report["markdown"], "utf-8")
    print(out)


def _args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tag", required=True)
    parser.add_argument("--split", choices=("tune", "holdout", "all"), default="tune")
    parser.add_argument("--sources", default="")
    parser.add_argument("--max-series", type=int, default=0)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--judge-concurrency", type=int, default=3)
    parser.add_argument("--overrides", type=Path, default=None, help="덮어쓰기 경로→값 JSON")
    return parser.parse_args()


if __name__ == "__main__":
    asyncio.run(main())
