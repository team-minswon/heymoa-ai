"""실제 전사로 실시간 lane과 종료 분석을 끝까지 재고 판정합니다 (PRO-33).

**수동 실행 전용입니다. LLM을 실제로 부르므로 과금됩니다.**

한 회의를 이렇게 봅니다.

1. 확정 전사를 토큰 예산으로 잘라 **실시간 분류기**에 순서대로 넣고, batch마다 왕복을 잽니다
2. 그 결과로 **후보 원장**을 쌓습니다 — server(APP-453)가 할 상태 전이를 여기서 흉내 냅니다
3. 같은 전사를 **종료 분석**에 두 번 넣습니다. 전사만 / 전사+원장
4. 둘을 견주어 **무엇이 늘고 줄었는지**를 냅니다

왜 A/B인가 — 원장을 더하면 요약이 원장 쪽으로 쏠려 **항목이 줄어드는** 실패가 실제로
있었습니다(`decisions` 7건 → 2건). 한 번만 돌리면 그것이 안 보입니다.

전사 출처는 둘 중 하나입니다.

  --db     heymoa-server DB에서 직접 읽습니다. `LIVE_VERIFY_DB_URL`이 필요합니다
  --case   레포의 eval 케이스를 씁니다. 자격 증명 없이 도는 경로입니다

실행:
  # 실제 전사
  LIVE_VERIFY_DB_URL='postgresql+psycopg://…' uv run python scripts/verify_live_context.py \
      --db --note 0K9GVJT2C4Q1Z

  # 자격 증명 없이
  uv run python scripts/verify_live_context.py \
      --case tests/evaluation/analysis/cases/long-commerce-release.json
"""

import argparse
import asyncio
import hashlib
import json
import os
import statistics
import sys
import time
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tests.doubles.ports import SnapshotShortlistIndex
from tests.evaluation.analysis.rules import RULES, fields_of

from heymoa.application.dto.live import Change, Citation
from heymoa.application.dto.live_context import (
    CandidateHead,
    ClassificationSnapshot,
    SnapshotSegment,
)
from heymoa.application.identifiers.tsid import Tsid, new_tsid, parse_tsid
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.domain.entities.analysis import AnalysisResult
from heymoa.domain.entities.ledger import CandidateLedger, LedgerCandidate, LedgerEvidence
from heymoa.domain.entities.transcript import Transcript, TranscriptSegment
from heymoa.domain.value_objects.change import CitationRole, Operation
from heymoa.domain.value_objects.proposal import CloseReason, ProposalKind, ProposalStatus
from heymoa.domain.value_objects.speaker_state import SpeakerState
from heymoa.infrastructure.agent.analysis.analyzer import LangGraphAnalyzer
from heymoa.infrastructure.agent.live.classifier import build_live_context_classifier
from heymoa.infrastructure.config.settings import LlmSettings
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from heymoa.infrastructure.policies.loading import load_policies

SPEAKER_QUERY = """
    SELECT j.stage,
           j.outcome,
           t.speaker_label,
           u.name AS assigned_name
    FROM diarization_jobs j
    LEFT JOIN diarization_turns t ON t.diarization_job_id = j.id
    LEFT JOIN speaker_assignments a
           ON a.note_id = j.note_id AND a.speaker_label = t.speaker_label
    LEFT JOIN note_participants p ON p.id = a.participant_id
    LEFT JOIN users u ON u.id = p.user_id
    WHERE j.note_id = %(note_id)s
"""
"""화자 문맥입니다. **segment에 붙은 label만 보면 안 됩니다** — 화자 분리가 끝나지 않았거나
실패한 회의도 label이 남아 있어서, 그것만 보면 production이 `NONE`으로 보내는 회의를
`LABELED`로 착각합니다.
"""

type Row = tuple[Any, ...]
"""DB 한 줄입니다. 컬럼 순서는 조회가 정합니다."""


@dataclass(frozen=True)
class Source:
    """한 회의의 입력입니다. **실시간과 종료 분석이 서로 다른 것을 받습니다.**"""

    segments: tuple[SnapshotSegment, ...]
    speaker_state: SpeakerState
    times: dict[int, tuple[int, int]]
    speakers: dict[int, str | None]
    expect: dict[str, Any] | None = None


BATCH_TOKENS = 150
"""APP-466의 시작값입니다. 실측이 서면 그 값으로 바꿉니다."""

SEGMENT_QUERY = """
    SELECT s.id,
           s.sequence,
           s.text,
           s.started_at_ms,
           s.ended_at_ms,
           s.speaker_label
    FROM transcript_segments s
    WHERE s.note_id = %(note_id)s
    ORDER BY s.sequence
"""
"""**heymoa-server 정본의 표입니다.** 이름이 바뀌면 여기 한 곳만 고칩니다.

화자는 배정된 이름이 있으면 그것을, 없으면 라벨을 씁니다 — server의 `SpeakerContextHandler`와
같은 순서입니다.
"""


@dataclass
class Candidate:
    """원장의 한 후보. server가 저장할 상태를 여기서 흉내 냅니다."""

    proposal_id: Tsid
    kind: ProposalKind
    content: str
    revision: int = 1
    status: ProposalStatus = ProposalStatus.OPEN
    close_reason: CloseReason | None = None
    created: int = 0
    last: int = 0
    revisions: int = 0
    evidence: list[tuple[Tsid, int, CitationRole]] = field(default_factory=list)


PRIVATE_ENVIRONMENT = "private-eval"
TRACING_FLAGS = ("LANGCHAIN_TRACING_V2", "LANGSMITH_TRACING")


def private_runtime_failure(env: Mapping[str, str]) -> str | None:
    """**실제 전사를 읽기 전에 추적을 닫습니다.** 닫히지 않았으면 그 사유입니다.

    `.env`를 source하면 Langfuse key도 같이 올라옵니다. 그대로 돌면 회의 원문과 모델 입력이
    trace로 나갑니다 — APP-452 private 계약이 금지한 자리입니다. **켜져 있으면 호출 전에
    실패합니다.**
    """
    for name in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"):
        if env.get(name):
            return f"{name}가 비어 있지 않습니다"
    if env.get("LANGFUSE_ENVIRONMENT") != PRIVATE_ENVIRONMENT:
        return f"LANGFUSE_ENVIRONMENT가 {PRIVATE_ENVIRONMENT}가 아닙니다"
    for flag in TRACING_FLAGS:
        if env.get(flag, "").lower() in {"1", "true", "yes"}:
            return f"{flag}가 켜져 있습니다"
    return None


def _require_private_runtime() -> None:
    if (failure := private_runtime_failure(os.environ)) is not None:
        raise SystemExit(f"추적이 열려 있어 실행하지 않습니다: {failure}")


def _batches(
    segments: tuple[SnapshotSegment, ...], codec: TiktokenCodec
) -> Iterator[tuple[SnapshotSegment, ...]]:
    """발화 경계에서만 자릅니다. 근거 앵커가 발화 식별자라 조각에는 식별자가 없습니다."""
    batch: list[SnapshotSegment] = []
    total = 0
    for segment in segments:
        batch.append(segment)
        total += codec.size_of(segment.text)
        if total >= BATCH_TOKENS:
            yield tuple(batch)
            batch, total = [], 0
    if batch:
        yield tuple(batch)


def _links(citations: Sequence[Citation]) -> list[tuple[Tsid, int, CitationRole]]:
    return [(c.utterance.segment_id, c.utterance.sequence, c.role) for c in citations]


def _created_of(links: Sequence[tuple[Tsid, int, CitationRole]]) -> int:
    """**`SUPPORTS`의 최소 sequence입니다.** 후보가 처음 생긴 자리를 그것으로 봅니다."""
    supports = [seq for _, seq, role in links if role is CitationRole.SUPPORTS]
    return min(supports) if supports else min((seq for _, seq, _ in links), default=0)


def _last_of(links: Sequence[tuple[Tsid, int, CitationRole]]) -> int:
    return max((seq for _, seq, _ in links), default=0)


def _new_candidate(kind: ProposalKind, content: str, evidence: Sequence[Citation]) -> Candidate:
    links = _links(evidence)
    return Candidate(
        proposal_id=new_tsid(),
        kind=kind,
        content=content,
        created=_created_of(links),
        last=_last_of(links),
        evidence=list(links),
    )


def _revise(found: Candidate, evidence: Sequence[Citation]) -> None:
    """의미 revision입니다. **evidence를 새 revision 것으로 갈고** `last`는 앞으로만 갑니다."""
    links = _links(evidence)
    found.evidence = list(links)
    found.last = max(found.last, _last_of(links))
    found.revision += 1
    found.revisions += 1


def _apply(ledger: list[Candidate], delta: Change, sequence: int) -> None:
    """원장을 APP-453이 저장할 모양대로 굴립니다.

    **`sequence`가 아니라 evidence가 `created`·`last`를 정합니다.** batch 끝으로 두면 실제
    저장값과 달라지고, 그 원장으로 잰 품질은 프로덕션의 것이 아닙니다.
    """
    if delta.operation is Operation.CREATE:
        if delta.kind is None or delta.content is None:
            raise ValueError("CREATE 에 kind 와 content 가 없습니다")
        ledger.append(_new_candidate(delta.kind, delta.content, delta.citations))
        return
    if delta.target is None:
        raise ValueError("대상 없는 변경입니다")
    found = next((c for c in ledger if c.proposal_id == delta.target.id), None)
    if found is None:
        return
    if delta.operation in (Operation.AMEND, Operation.CORRECT):
        found.content = delta.content or found.content
        _revise(found, delta.citations)
    elif delta.operation is Operation.RETRACT:
        found.status = ProposalStatus.CLOSED
        found.close_reason = CloseReason.RETRACTED
        _revise(found, delta.citations)
    elif delta.operation is Operation.RESOLVE:
        found.status = ProposalStatus.CLOSED
        found.close_reason = CloseReason.RESOLVED
        # **질문의 근거와 `last`는 그대로 둡니다.** 계약이 그렇게 정했습니다 —
        # "`RESOLVE` Question closed revision은 기존 값을 유지"(`spec.md`), 그리고 질문의
        # closed revision에는 evidence link를 복제하지 않습니다(`spec.md:723`).
        found.revision += 1
        found.revisions += 1
        for result in delta.results:
            ledger.append(_new_candidate(result.kind, result.content, result.citations))
    elif delta.operation is Operation.REAFFIRM:
        # **새 revision을 안 만듭니다.** 현 revision에 (segmentId, role)로 dedupe해 붙이고
        # 실제로 들어간 것이 있을 때만 `last`가 갑니다.
        seen = {(sid, role) for sid, _, role in found.evidence}
        added = [link for link in _links(delta.citations) if (link[0], link[2]) not in seen]
        found.evidence.extend(added)
        found.last = max(found.last, _last_of(added)) if added else found.last


def _from_db(note_id: str) -> Source:
    """heymoa-server DB에서 확정 전사와 화자 문맥을 읽습니다."""
    import psycopg

    url = os.environ.get("LIVE_VERIFY_DB_URL")
    if not url:
        raise SystemExit("LIVE_VERIFY_DB_URL이 없습니다. --case로 돌리거나 값을 주세요.")
    with psycopg.connect(url.replace("postgresql+psycopg://", "postgresql://")) as conn:
        rows = conn.execute(SEGMENT_QUERY, {"note_id": note_id}).fetchall()
        speaker_rows = conn.execute(SPEAKER_QUERY, {"note_id": note_id}).fetchall()
    if not rows:
        raise SystemExit(f"전사가 없습니다: note_id={note_id}")
    state, names = speaker_context(speaker_rows)
    segments, times, speakers = _read_rows(rows, names)
    return Source(segments, state, times, speakers)


def speaker_context(rows: Sequence[Row]) -> tuple[SpeakerState, dict[str, str]]:
    """server의 `DiarizationViewHandler.statusOf` + `SpeakerContextHandler.of`와 같은 판정입니다.

    | 조건 | 결과 |
    |---|---|
    | `outcome=FAILED` 또는 단계가 `MAPPED` 전 | `NONE`, 이름 없음 |
    | 화자가 없음 | `NONE`, 이름 없음 |
    | 배정된 이름이 하나라도 있음 | `NAMED` |
    | 라벨만 있음 | `LABELED` |
    """
    if not rows:
        return SpeakerState.NONE, {}
    stage, outcome = str(rows[0][0]), rows[0][1]
    mapped = outcome != "FAILED" and stage not in {"READY", "ASSEMBLING", "SUBMITTED"}
    labels = {str(row[2]) for row in rows if row[2]}
    if not mapped or not labels:
        return SpeakerState.NONE, {}
    # **미배정 라벨도 map에 들어갑니다** — server가 `assignedName ?: "화자 ${label}"`로 채웁니다.
    # 비워 두면 그 발화만 화자가 사라져 실제 payload와 달라집니다.
    assigned = {str(row[2]): str(row[3]) for row in rows if row[2] and row[3]}
    names = {label: assigned.get(label, f"화자 {label}") for label in labels}
    return (SpeakerState.NAMED if assigned else SpeakerState.LABELED), names


def _read_rows(
    rows: Sequence[Row], names: Mapping[str, str]
) -> tuple[tuple[SnapshotSegment, ...], dict[int, tuple[int, int]], dict[int, str | None]]:
    """실시간 입력과 종료 분석 입력을 **갈라서** 만듭니다.

    실시간 분류기는 **raw text만** 받습니다 — snapshot 계약이 화자를 뺍니다. 종료 분석은
    화자를 별도 필드로 받습니다.
    """
    segments = tuple(
        SnapshotSegment(
            segment_id=parse_tsid(str(row[0])),
            sequence=int(row[1]),
            text=str(row[2]),
        )
        for row in rows
    )
    # `or 0`을 쓰지 않습니다 — DB가 NOT NULL이라 null이 오면 그것이 드러나야 합니다.
    times = {int(row[1]): (int(row[3]), int(row[4])) for row in rows}
    speakers = {int(row[1]): names.get(str(row[5])) if row[5] else None for row in rows}
    return segments, times, speakers


def _from_case(path: Path) -> Source:
    case = json.loads(path.read_text())
    # 실시간 입력은 raw text 입니다. 화자는 종료 분석에만 별도 필드로 갑니다.
    segments = tuple(
        SnapshotSegment(new_tsid(), index, text)
        for index, (_, text) in enumerate(case["segments"], 1)
    )
    times = {s.sequence: (s.sequence * 1000, s.sequence * 1000 + 900) for s in segments}
    speakers = {
        s.sequence: (who or None) for s, (who, _) in zip(segments, case["segments"], strict=True)
    }
    # **합성 케이스도 실제 의미를 씁니다.** 화자가 없는 전사를 `NAMED`로 두면 담당자를
    # 뽑아도 되는 줄 알고 지어냅니다.
    state = SpeakerState.NAMED if any(speakers.values()) else SpeakerState.NONE
    return Source(segments, state, times, speakers, case["expect"])


async def _run_lane(
    segments: tuple[SnapshotSegment, ...],
    classifier: ContextClassifier,
    codec: TiktokenCodec,
    index: SnapshotShortlistIndex,
    max_context_segments: int,
) -> tuple[list[Candidate], list[float], int]:
    ledger: list[Candidate] = []
    latencies: list[float] = []
    drops = 0
    for batch in _batches(segments, codec):
        # **실제 배포와 같은 폭입니다.** 회의 전체를 주면 shortlist와 렌더 입력이 넓어져
        # 평가가 거짓이 됩니다.
        context_from = (
            max(segments[0].sequence, batch[0].sequence - max_context_segments)
            if batch[0].sequence > segments[0].sequence
            else None
        )
        heads = tuple(
            CandidateHead(
                proposal_id=c.proposal_id,
                ordinal=index,
                revision=c.revision,
                kind=c.kind,
                status=c.status,
                close_reason=c.close_reason,
                content=c.content,
                created_sequence=c.created,
                last_evidence_sequence=c.last,
                ai_semantic_revision_count=c.revisions,
            )
            for index, c in enumerate(ledger, 1)
        )
        snapshot = ClassificationSnapshot(
            snapshot_key=hashlib.sha256(str(batch[-1].sequence).encode()).hexdigest(),
            note_id=new_tsid(),
            meeting_ended=False,
            max_sequence=segments[-1].sequence,
            boundary_sequence=None,
            from_sequence=batch[0].sequence,
            to_sequence=batch[-1].sequence,
            context_from_sequence=context_from,
            batch=batch,
            before_sequence=tuple(
                s
                for s in segments
                if context_from is not None and context_from <= s.sequence < batch[0].sequence
            ),
            candidates=heads,
        )
        started = time.perf_counter()
        result = await classifier.classify(index.mirror(snapshot), run_key=new_tsid().to_string())
        latencies.append(time.perf_counter() - started)
        drops += len(result.drops)
        for delta in result.changes:
            _apply(ledger, delta, batch[-1].sequence)
        print(
            f"  batch {batch[0].sequence:>4}-{batch[-1].sequence:<4} {latencies[-1]:5.2f}s "
            f"적용={len(result.changes)} drop={len(result.drops)} 원장={len(ledger)}"
        )
    return ledger, latencies, drops


def _domain_ledger(ledger: list[Candidate]) -> CandidateLedger:
    return CandidateLedger(
        snapshot_key="verify",
        candidates=tuple(
            LedgerCandidate(
                candidate_id=c.proposal_id.to_string(),
                revision=c.revision,
                kind=c.kind,
                status=c.status,
                close_reason=c.close_reason,
                content=c.content,
                evidence=tuple(
                    LedgerEvidence(segment_id=sid.to_string(), sequence=seq, role=role)
                    for sid, seq, role in c.evidence
                    if role in (CitationRole.SUPPORTS, CitationRole.REFUTES)
                ),
            )
            for c in ledger
        ),
    )


def _counts(outcome: AnalysisResult) -> dict[str, int]:
    return {key: len(items) for key, items in outcome.sections.items()}


def shrunk_sections(
    without: AnalysisResult, with_ledger: AnalysisResult
) -> dict[str, tuple[int, int]]:
    """원장을 더했더니 줄어든 섹션을 보조 관측값으로 냅니다."""
    left, right = _counts(without), _counts(with_ledger)
    return {key: (left[key], right.get(key, 0)) for key in left if right.get(key, 0) < left[key]}


def quality_failures(
    outcome: AnalysisResult, transcript: Transcript, expect: dict[str, Any] | None
) -> tuple[str, ...]:
    """기대값이 없어도 결과 자체로 판정 가능한 공통 규칙 위반을 반환합니다."""
    fields = fields_of(outcome, transcript)
    return tuple(name for name, rule in RULES if rule(fields, expect or {}) is False)


def _verdict(
    without: AnalysisResult,
    with_ledger: AnalysisResult,
    failures: Sequence[str] = (),
) -> bool:
    """판정을 찍고 **통과 여부**를 냅니다. 부르는 쪽이 종료 코드로 씁니다."""
    left, right = _counts(without), _counts(with_ledger)
    shrunk = shrunk_sections(without, with_ledger)
    adopted = sum(
        len(item.source_candidates) for items in with_ledger.sections.values() for item in items
    )
    print("\n판정")
    print(f"  전사만       {left}")
    print(f"  전사+원장     {right}")
    print(f"  채택 pair    {adopted}건")
    if shrunk:
        print(f"  △ 원장을 더했더니 줄어든 섹션이 있습니다: {shrunk}")
        print("    개수만으로 옳은 정리와 핵심 누락을 구분하지 않습니다.")
    if failures:
        print(f"  ✗ 최종 응답이 의미 규칙을 어겼습니다: {', '.join(failures)}")
        return False
    print("  ✓ 최종 응답이 의미 규칙을 지켰습니다")
    return True


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", action="store_true", help="heymoa-server DB에서 전사를 읽습니다")
    parser.add_argument("--note", help="--db일 때 대상 noteId")
    parser.add_argument("--case", type=Path, help="레포 eval 케이스 경로")
    args = parser.parse_args()

    _require_private_runtime()
    if args.db:
        if not args.note:
            raise SystemExit("--db에는 --note가 필요합니다")
        source = _from_db(args.note)
    elif args.case:
        source = _from_case(args.case)
    else:
        raise SystemExit("--db 또는 --case 중 하나가 필요합니다")

    _require_private_runtime()
    if not os.environ.get("LLM_API_KEY"):
        raise SystemExit("LLM_API_KEY가 없습니다. 이 스크립트는 실제 모델을 부릅니다.")

    codec = TiktokenCodec()
    policies = load_policies()
    settings = LlmSettings()
    prompts = StaticPrompts(policies.prompt_fallbacks)
    models = ModelRegistry(
        settings.api_key.get_secret_value(),
        settings.base_url,
        timeout_seconds=policies.gateway.request_timeout_seconds,
        providers=policies.gateway.allowed_providers,
    )

    segments = source.segments
    print(f"■ 발화 {len(segments)}개 · 화자 {source.speaker_state}")
    # 이 스크립트에는 후보 피드도 DB 도 없습니다. 색인 자리를 snapshot 이 대신하지
    # 않으면 신선도 판정이 후보를 전부 빼고, 재려던 왕복이 빈 shortlist 의 왕복이 됩니다.
    index = SnapshotShortlistIndex()
    ledger, latencies, drops = await _run_lane(
        segments,
        build_live_context_classifier(models, prompts, policies.live.context, index),
        codec,
        index,
        policies.live.max_context_segments,
    )
    ordered = sorted(latencies)
    print(
        f"\n실시간성: batch {len(ordered)}개 · p50 {statistics.median(ordered):.2f}s"
        f" · max {ordered[-1]:.2f}s · drop {drops}건"
    )
    print(f"원장 {len(ledger)}건")
    for candidate in ledger:
        closed = "" if candidate.close_reason is None else f"·{candidate.close_reason}"
        print(f"  [{candidate.kind}{closed}] {candidate.content}")
    empty = not ledger
    if empty:
        print("  ✗ 원장이 비었습니다. 실시간 lane이 아무것도 못 잡고 있습니다.")

    transcript = Transcript(
        segments=tuple(
            TranscriptSegment(
                segment_id=s.segment_id,
                text=s.text,
                start_ms=source.times[s.sequence][0],
                end_ms=source.times[s.sequence][1],
                speaker=source.speakers.get(s.sequence),
            )
            for s in segments
        ),
        speaker_state=source.speaker_state,
    )
    analyzer = LangGraphAnalyzer(load_policies().analysis, models, prompts)
    without = await analyzer.analyze(transcript, run_key=new_tsid().to_string())
    with_ledger = await analyzer.analyze(
        transcript, ledger=_domain_ledger(ledger), run_key=new_tsid().to_string()
    )
    for label, outcome in (("전사만", without), ("전사+원장", with_ledger)):
        print(f"\n=== {label} ===")
        for key, items in outcome.sections.items():
            print(f"  [{key}]")
            for item in items:
                adopted = "".join(
                    f" ←{s.candidate_id[-6:]}@r{s.revision}" for s in item.source_candidates
                )
                print(f"    - {item.content}{adopted}")
    failures = quality_failures(with_ledger, transcript, source.expect)
    passed = _verdict(without, with_ledger, failures)
    # **✗를 찍고 0으로 끝나면 아무것도 못 막습니다.** 부르는 쪽이 종료 코드를 봅니다.
    return 0 if passed and not empty else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
