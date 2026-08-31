"""세션 JSONL 을 받아 replay 하고 세션별 지표를 JSONL 로 냅니다.

연구 저장소가 이것을 **heymoa-ai 자신의 env 안에서** 부릅니다. 의존성을 복제하지 않는 이유는
`heymoa_ai_commit` 통제가 코드뿐 아니라 의존성 버전까지 가리켜야 하기 때문입니다.

    uv run python -m tests.replay.cli --arm A < sessions.jsonl > reports.jsonl

입력 한 줄: {"session": "<id>", "utterances": [{"text": "...", "finalized_after_ms": 0}, ...]}
"""

import argparse
import asyncio
import collections
import itertools
import json
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from heymoa.application.dto.live_context import (
    ClassificationResult,
    ClassificationSnapshot,
    CreateDelta,
    RenderedLine,
    ResolvedDelta,
    ResolveDelta,
    ResolvedEvidence,
)
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.application.policies.nodes import Effort
from heymoa.domain.value_objects.live_context import CandidateKind, EvidenceRole, LineSource
from heymoa.infrastructure.agent.live.classifier import build_live_context_classifier
from heymoa.infrastructure.agent.live.inputs.vectors import QueryVectors
from heymoa.infrastructure.config.settings import LlmSettings
from heymoa.infrastructure.llm.embeddings import build_embeddings
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from heymoa.infrastructure.observability.live_classifier import LiveClassifierObserver
from heymoa.infrastructure.observability.metrics import cache_tokens
from heymoa.infrastructure.policies.live import LIVE_CONTEXT_NODE
from heymoa.infrastructure.policies.loading import load_prompts
from tests.doubles.ports import SnapshotShortlistIndex
from tests.replay.session import ReplayReport, Utterance, replay_session

_ARMS: dict[str, tuple[int, float]] = {
    "A": (150, 15.0),
    "A-prime": (150, 40.0),
}
"""팔마다 (token_threshold, time_threshold_seconds). 구조는 같고 임계만 다릅니다."""

_KINDS = tuple(CandidateKind)


@dataclass(slots=True)
class FakeClassifier:
    """모델을 부르지 않고 후보만 쌓습니다. 게이트·cycle·입력 크기 구조를 재는 데 씁니다.

    `create_every` cycle 마다 CREATE 하나를 냅니다. 기본 3 은 검출률 30% 가정에서 왔습니다.
    """

    create_every: int = 3
    calls: int = 0

    async def __call__(self, snapshot: ClassificationSnapshot) -> ClassificationResult:
        self.calls += 1
        deltas: tuple[ResolvedDelta, ...] = ()
        if self.calls % self.create_every == 0:
            segment = snapshot.batch[0]
            deltas = (
                CreateDelta(
                    output_ordinal=0,
                    result_kind=_KINDS[self.calls % len(_KINDS)],
                    content=f"세션 {snapshot.note_id.to_string()} cycle {self.calls} 후보",
                    evidence=(
                        ResolvedEvidence(
                            role=EvidenceRole.SUPPORTS,
                            line=RenderedLine(
                                line=len(snapshot.before_sequence) + 1,
                                source=LineSource.BATCH,
                                segment_id=segment.segment_id,
                                sequence=segment.sequence,
                                start_offset=0,
                                end_offset=len(segment.text),
                                rendered_text_hash="0" * 64,
                            ),
                        ),
                    ),
                    context_anchors=(),
                ),
            )
        return ClassificationResult(
            raw_delta_count=len(deltas),
            deltas=deltas,
            drops=(),
            line_map=(),
            shortlist=(),
            partial_invalid=False,
            semantic_unit_count=len(deltas),
            raw_delta_saturated=False,
            semantic_unit_saturated=False,
            model_version="fake",
            prompt_version="fake",
            tokenizer_version="fake",
            shortlist_version="v1",
        )


def _git(root: Path, *args: str) -> str:
    """porcelain 은 **strip 하지 않습니다.** 첫 줄의 선행 공백이 상태 코드의 일부라
    잘라내면 경로 첫 글자가 날아갑니다 (` M tests/x` → `M tests/x` → `ests/x`).
    """
    # 인자는 전부 이 파일 안의 리터럴입니다. shell 을 쓰지 않습니다.
    return subprocess.run(  # noqa: S603
        ["git", "-C", str(root), *args],
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def _commit() -> dict[str, Any]:
    """더러운 경로를 **함께** 남깁니다.

    `-dirty` 한 글자로는 그 오염이 replay 경로와 상관있는지 알 수 없습니다. 경로를 남기면
    읽는 쪽이 판단할 수 있고, 남의 미커밋 작업을 건드리지 않고도 재현성을 주장할 수 있습니다.
    """
    root = Path(__file__).resolve().parents[2]
    dirty = [line[3:] for line in _git(root, "status", "--porcelain").splitlines() if line]
    return {"head": _git(root, "rev-parse", "HEAD").strip(), "dirtyPaths": sorted(dirty)}


def _evidence(items: Any) -> list[dict[str, Any]]:
    """근거를 **role 과 함께** 냅니다.  sequence 만 내면 저장층이 라벨을 못 붙입니다.

    role 은 명제와 발화를 잇는 **간선의 라벨**입니다 (`contracts.Rel` 의 앞 넷과 글자까지
    같습니다).  여기서 버리면 KB 그래프가 `EVIDENCED_BY` 하나로 뭉뚱그린 간선밖에 못
    만듭니다 — 무엇이 뒤집었고 무엇이 조건이었는지가 사라집니다.

    `sequence` 로 정렬해 안정적입니다.  같은 sequence 에 role 이 둘이면 둘 다 냅니다.
    """
    return [
        {"sequence": sequence, "role": role}
        for sequence, role in sorted({(item.line.sequence, item.role.value) for item in items})
    ]


def _delta_rows(report: ReplayReport) -> list[dict[str, Any]]:
    """델타를 내용까지 남깁니다. 개수만 세면 옳은지 그른지를 영영 못 봅니다."""
    rows: list[dict[str, Any]] = []
    for cycle in report.cycles:
        if cycle.result is None:
            continue
        # `created` 는 delta 와 자리가 맞습니다. 거절된 cycle 은 빈 튜플이라 zip 이 비어
        # 버리므로, 그때는 delta 마다 빈 목록을 채웁니다.
        issued = cycle.created or ((),) * len(cycle.result.deltas)
        for delta, made in zip(cycle.result.deltas, issued, strict=True):
            row: dict[str, Any] = {
                "cycle": cycle.index,
                "candidatesBefore": cycle.candidates_before,
                # **이 delta 가** 발급한 후보입니다. cycle 단위로 실으면 한 cycle 의 delta
                # 셋이 같은 셋을 저마다 주장해, 채점 결과를 후보에 되붙일 수 없습니다.
                "created": [
                    {"candidateId": candidate_id, "ordinal": ordinal}
                    for candidate_id, ordinal in made
                ],
                # `created` 가 비었다는 것만으로는 거절된 cycle 과 update 만 있던 cycle 이
                # 안 갈립니다. 문자열(`ledgerViolations`)을 파싱해 알아내면 깨집니다.
                "applied": cycle.applied,
                "operation": delta.operation.value,
                "target": getattr(delta, "target_candidate_id", None),
                # sequence 만 남기던 자리입니다. 옛 산출과 견주려고 그대로 두고,
                # role 이 붙은 `evidence` 를 나란히 냅니다.
                "evidenceSequences": sorted(
                    {item.line.sequence for item in getattr(delta, "evidence", ())}
                ),
                "evidence": _evidence(getattr(delta, "evidence", ())),
            }
            row["target"] = row["target"].to_string() if row["target"] is not None else None
            # ordinal 로도 싣습니다. candidate_id 만으로는 사후에 후보를 못 맞춥니다.
            row["targetOrdinal"] = report.ordinals.get(row["target"]) if row["target"] else None
            if isinstance(delta, ResolveDelta):
                row["results"] = [
                    {
                        "kind": item.result_kind.value,
                        "content": item.content,
                        # 결과마다 근거가 다릅니다. RESOLVE 의 evidenceSequences 는 비어
                        # 있어서(질문 쪽 delta 라) 여기 없으면 답의 근거를 잃습니다.
                        "evidenceSequences": sorted(
                            {entry.line.sequence for entry in item.evidence}
                        ),
                        "evidence": _evidence(item.evidence),
                    }
                    for item in delta.results
                ]
            else:
                kind = getattr(delta, "result_kind", None)
                row["kind"] = kind.value if kind is not None else None
                row["content"] = getattr(delta, "content", None)
            rows.append(row)
    return rows


def _cycle_rows(report: ReplayReport) -> list[dict[str, Any]]:
    """**모든 cycle** 을 남깁니다 — 아무것도 안 낸 것까지.

    지금까지 침묵한 cycle 은 `emptyCycles` 개수로만 남았습니다.  우리 회의 표본에서
    628 중 263 (41.9%) 이고 AI Hub 대조군에서는 547 중 43 (7.9%) 이라 **5 배 차이**인데,
    그 안을 볼 수가 없어서 셋을 못 갈랐습니다.

        내용이 정말 없었다        침묵이 옳다
        전사가 깨져 못 읽었다      recall 손실.  이 시스템의 최대 미지 영역
        프롬프트가 보수적이다      튜닝 대상

    `analysis` 를 함께 싣는 이유가 이것입니다 — 강도가 `none` 이라 그 칸이 모델의
    유일한 사고 자리이고, 침묵한 cycle 에서는 **그것이 곧 "왜 침묵했나"** 입니다.

    ☠ 산출이 커집니다.  `silent` 만 남기지 않고 전부 남기는 것은, 침묵한 쪽만 실으면
    말한 쪽과 견줄 수가 없어서입니다 — 같은 gate·같은 batch 크기에서 갈렸는지가 질문입니다.
    """
    rows: list[dict[str, Any]] = []
    for cycle in report.cycles:
        result = cycle.result
        rows.append(
            {
                "cycle": cycle.index,
                "gate": cycle.gate.value,
                "fromSequence": cycle.from_sequence,
                "toSequence": cycle.to_sequence,
                "batchTokens": cycle.batch_tokens,
                "candidatesBefore": cycle.candidates_before,
                "elapsedMs": cycle.elapsed_ms,
                # 셋이 다릅니다. 모델이 아무 명제도 안 냈나 · 냈는데 전부 버려졌나 · 호출이 터졌나.
                "deltas": len(result.deltas) if result else 0,
                "drops": len(result.drops) if result else 0,
                "rawDeltaCount": result.raw_delta_count if result else 0,
                "error": cycle.error,
                "analysis": result.analysis if result else "",
            }
        )
    return rows


def _segment_rows(report: ReplayReport) -> dict[str, dict[str, str]]:
    """근거가 가리키는 발화입니다. sequence 로 찾고 **원문과 segmentId 를 함께** 냅니다.

    이 회차가 실제로 본 것만 남깁니다 — 세션 전량을 실으면 기록이 커지고, 안 본 발화는
    판정에 쓸 일이 없습니다.

    `segmentId` 가 필요한 이유: `sequence` 는 세션 안에서만 뜻이 있는 지역 번호라
    저장층이 그것으로 노드를 만들면 **세션이 다르면 충돌합니다.** KB 그래프의 세그먼트
    노드는 전역 id 여야 합니다.
    """
    wanted: set[int] = set()
    for cycle in report.cycles:
        if cycle.result is None or not cycle.result.deltas:
            # ★ 침묵한 cycle 의 batch 도 담습니다. 그것이 무엇을 보고 침묵했는지가
            #   이 회차의 질문이고, 원문 없이는 `analysis` 만으로 못 봅니다.
            wanted.update(segment.sequence for segment in cycle.snapshot.batch)
        if cycle.result is None:
            continue
        for delta in cycle.result.deltas:
            for item in getattr(delta, "evidence", ()):
                wanted.add(item.line.sequence)
            for result in getattr(delta, "results", ()):
                for item in result.evidence:
                    wanted.add(item.line.sequence)
    texts: dict[str, dict[str, str]] = {}
    for cycle in report.cycles:
        for segment in cycle.snapshot.batch:
            if segment.sequence in wanted:
                texts[str(segment.sequence)] = {
                    "segmentId": segment.segment_id.to_string(),
                    "text": segment.text,
                }
    return dict(sorted(texts.items(), key=lambda item: int(item[0])))


def _shortlist_rows(report: ReplayReport) -> list[dict[str, Any]]:
    """cycle 마다 **어느 후보가 12칸에 들었는지**를 남깁니다.

    `channels` 는 *뽑힌* 것이 어느 축에서 왔나이고, 알아야 하는 것은 *놓친* 쪽입니다.
    12칸에 못 든 후보는 link 의 `target` enum 에 없어서 **문법적으로 이을 수 없고 CREATE 밖에
    못 합니다.** near-duplicate 가 여기서 납니다.

    실측에서 최장 세션은 후보가 최대 76개였고 64개가 매 cycle 탈락했습니다. 그런데 단위
    테스트가 덮는 것은 "13 중 12"이고 골든은 후보가 3개입니다 — 실제로 하는 일이 한 번도
    안 덮였습니다.

    이 줄이 있으면 사후에 셀 수 있습니다: CREATE 가 난 cycle 에서, 그 내용과 닮은 기존
    후보가 있었는데 12칸에 없었는가.

    경쟁이 없던 cycle(후보 0개)은 안 남깁니다. 12칸을 다 못 채운 cycle 은 남깁니다 —
    그것도 "탈락 0"이라는 사실입니다.
    """
    rows: list[dict[str, Any]] = []
    for cycle in report.cycles:
        if cycle.result is None or cycle.candidates_before == 0:
            continue
        offered = [item.ordinal for item in cycle.result.shortlist]
        rows.append(
            {
                "cycle": cycle.index,
                "candidatesBefore": cycle.candidates_before,
                "offered": offered,
                "dropped": cycle.candidates_before - len(offered),
            }
        )
    return rows


def _drop_rows(report: ReplayReport) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for cycle in report.cycles:
        if cycle.result is None:
            continue
        for drop in cycle.result.drops:
            rows.append(
                {
                    "cycle": cycle.index,
                    "candidatesBefore": cycle.candidates_before,
                    "reason": drop.reason.value,
                    "raw": json.dumps(drop.raw_delta, ensure_ascii=False)[:400],
                }
            )
    return rows


def _summary(report: ReplayReport, tokenizer: TiktokenCodec) -> dict[str, Any]:
    gates = collections.Counter(cycle.gate.value for cycle in report.cycles)
    batch = [cycle.batch_tokens for cycle in report.cycles]
    lines = report.batch_lines
    candidates = [cycle.candidates_before for cycle in report.cycles]
    window = [
        sum(tokenizer.size_of(item.text) for item in cycle.snapshot.before_sequence)
        for cycle in report.cycles
    ]
    return {
        "cycles": len(report.cycles),
        "gates": dict(gates),
        "batchTokens": {
            "mean": round(sum(batch) / len(batch), 1) if batch else 0,
            "min": min(batch, default=0),
            "max": max(batch, default=0),
        },
        "windowTokensOffered": {
            "mean": round(sum(window) / len(window), 1) if window else 0,
            "max": max(window, default=0),
        },
        "candidatesBefore": {
            "final": candidates[-1] if candidates else 0,
            "max": max(candidates, default=0),
            "cyclesOver12": sum(1 for value in candidates if value > 12),
        },
        "emitted": report.emitted,
        "dropped": report.dropped,
        "dropReasons": dict(collections.Counter(row["reason"] for row in _drop_rows(report))),
        "shortlists": _shortlist_rows(report),
        # 사람이 판정하려면 "무슨 발화를 보고 이 줄을 냈나" 가 필요합니다. `evidenceSequences`
        # 만 있으면 채점 종이를 만드는 쪽이 세션 파일과 매번 조인해야 하고, 조인이 어긋나면
        # **조용히 틀린 전사를 사람에게 보여줍니다.** 여기 직접 싣습니다.
        "segments": _segment_rows(report),
        # 침묵한 cycle 을 개수가 아니라 실물로 남깁니다. 모듈의 `_cycle_rows` 참조.
        "cycleRows": _cycle_rows(report),
        # cycle 전체 벽시계 표본입니다. 모델 시간과 빼면 우리 몫(검색·임베딩·검증)이 나옵니다.
        # 8초 deadline 을 지키는지는 이 값의 p95 가 정합니다.
        "cycleMsSamples": [cycle.elapsed_ms for cycle in report.cycles],
        "emptyCycles": report.empty_cycles,
        # 캐스케이드는 이 넷을 갈라야 읽힙니다. `emptyCycles` 하나로는 두 번째 호출을
        # 아낀 것인지 쓰고도 빈손인 것인지 구분되지 않습니다.
        "detection": {
            "undetectedCycles": report.undetected_cycles,
            "propositions": report.propositions,
            # 검출은 됐는데 델타가 0 인 cycle 입니다. link 를 부르고도 빈손인 것입니다.
            "detectedButEmpty": sum(
                1
                for cycle in report.cycles
                if cycle.result is not None
                and cycle.result.raw_delta_count > 0
                and not cycle.result.deltas
            ),
        },
        "batchLines": {
            "max": max(lines, default=0),
            "mean": round(sum(lines) / len(lines), 1) if lines else 0,
            "over40": sum(1 for value in lines if value > 40),
        },
        # 어느 축이 그 후보를 가장 높이 올렸는지입니다. 3축이 정말 독립인지를 봅니다 —
        # 한 축이 거의 전부를 차지하면 나머지 둘은 값을 안 낸 것입니다.
        "channels": dict(
            collections.Counter(
                item.channel.value
                for cycle in report.cycles
                if cycle.result is not None
                for item in cycle.result.shortlist
            )
        ),
        "ledgerViolations": report.ledger_violations,
        "errors": [cycle.error for cycle in report.cycles if cycle.error],
    }


@dataclass(slots=True)
class _CallTotals:
    calls: int = 0
    errors: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    reasoning_tokens: int = 0
    model_ms: int = 0
    samples: list[int] = field(default_factory=list)
    """호출마다의 소요입니다. **평균이 아니라 표본입니다** — live 는 8초 deadline 이라
    p95 가 판정이고, 합계만 남기면 되살릴 수 없습니다. 백분위 계산은 온톨로지가 합니다."""

    def report(self) -> dict[str, Any]:
        return {
            "calls": self.calls,
            "modelMsSamples": self.samples,
            "errors": self.errors,
            "inputTokens": self.input_tokens,
            "outputTokens": self.output_tokens,
            "cacheReadTokens": self.cache_read_tokens,
            # 쓰기는 읽기보다 비쌉니다(1.25배). prefix 가 매 cycle 바뀌면 읽기 0 에 쓰기만
            # 반복되어 캐시가 없는 것보다 **더 냅니다.** 읽기만 보면 그게 안 보입니다.
            "cacheWriteTokens": self.cache_write_tokens,
            "reasoningTokens": self.reasoning_tokens,
            "modelMs": self.model_ms,
        }


class LiveUsage(LiveClassifierObserver):
    """cycle 이 수천 개라 호출별로 남기지 않고 합계만 셉니다.

    **다만 `call` 로는 가릅니다.** detect 는 매 cycle 돌고 link 는 검출된 cycle 에만 도는데,
    합쳐 세면 cycle 당 평균이 두 호출의 혼합이 되어 어느 쪽도 못 읽습니다. 캐스케이드가
    비용을 실제로 아꼈는지가 이 분해에 달려 있습니다.
    """

    def __init__(self) -> None:
        self.by_call: dict[str, _CallTotals] = {}

    def _totals(self, call: str) -> _CallTotals:
        return self.by_call.setdefault(call, _CallTotals())

    @property
    def calls(self) -> int:
        return sum(item.calls for item in self.by_call.values())

    @property
    def errors(self) -> int:
        return sum(item.errors for item in self.by_call.values())

    def completed(
        self,
        *,
        run_key: str,
        call: str,
        model_version: str,
        model_ms: int | None,
        usage: Mapping[str, Any] | None,
        provider_request_id: str | None,
        provider_service_tier: str | None = None,
    ) -> None:
        totals = self._totals(call)
        totals.calls += 1
        totals.model_ms += model_ms or 0
        totals.samples.append(model_ms or 0)
        data = usage or {}
        totals.input_tokens += _count(data.get("input_tokens"))
        totals.output_tokens += _count(data.get("output_tokens"))
        entry = data.get("input_token_details")
        # 접두사를 무시하고 셉니다. live 는 `priority` tier 라 키가 `priority_cache_read` 입니다.
        totals.cache_read_tokens += cache_tokens(entry, "cache_read")
        totals.cache_write_tokens += cache_tokens(entry, "cache_creation")
        entry = data.get("output_token_details")
        if isinstance(entry, Mapping):
            totals.reasoning_tokens += _count(entry.get("reasoning"))

    def failed(
        self,
        *,
        run_key: str,
        call: str,
        model_version: str,
        model_ms: int | None,
        error: BaseException,
    ) -> None:
        totals = self._totals(call)
        totals.calls += 1
        totals.errors += 1
        totals.model_ms += model_ms or 0
        totals.samples.append(model_ms or 0)

    def report(self) -> dict[str, Any]:
        """합계와 호출별 분해를 함께 냅니다.

        합계를 남기는 것은 옛 회차(단일 호출)와 같은 자리에서 읽히게 하기 위해서입니다.
        다만 캐스케이드에서 합계의 "호출당 평균"은 두 호출의 혼합이라 그대로 비교하면
        안 됩니다 — `byCall` 을 봐야 합니다.
        """
        merged = _CallTotals()
        for totals in self.by_call.values():
            merged.calls += totals.calls
            merged.errors += totals.errors
            merged.input_tokens += totals.input_tokens
            merged.output_tokens += totals.output_tokens
            merged.cache_read_tokens += totals.cache_read_tokens
            merged.cache_write_tokens += totals.cache_write_tokens
            merged.reasoning_tokens += totals.reasoning_tokens
            merged.model_ms += totals.model_ms
            merged.samples.extend(totals.samples)
        return {
            **merged.report(),
            "byCall": {call: totals.report() for call, totals in sorted(self.by_call.items())},
        }


def _count(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _live_classifier(
    observer: LiveUsage,
    effort: Effort | None,
    embeddings: bool,
    shortlist: int | None,
    window: int | None,
) -> tuple[Any, QueryVectors | None, SnapshotShortlistIndex]:
    """배포와 **같은 조립**을 씁니다.

    `embeddings` 를 안 넘기면 `vectors=None` 이 되어 의미 축이 통째로 빠집니다. 끄고 재는
    것 자체는 팔로 쓸 수 있으므로 인자로 둡니다. 다만 기본은 배포와 같습니다.

    **색인은 snapshot 이 대신합니다.** replay 에는 후보 피드도 DB 도 없어서, 진짜
    `PgContextIndex` 를 끼우면 색인이 빈 채로 신선도 판정이 후보를 전부 뺍니다 — 여기서
    나오는 것은 축의 상대 순위가 아니라 왕복 시간과 모델 출력입니다.

    분류기 하나를 세션들이 나눠 쓰므로 대역도 하나입니다. **회의별로 갈라 담는 것이
    그 대역의 약속**이라 `--concurrency` 로 겹쳐 돌려도 세션 간 후보가 안 섞입니다.
    """
    settings = LlmSettings()
    api_key = settings.api_key.get_secret_value()
    if not api_key:
        raise SystemExit("LLM_API_KEY 가 없습니다")
    if settings.api_base is not None:
        raise SystemExit("실제 실행에서는 LLM_BASE_URL 을 비워야 합니다")
    cache = (
        QueryVectors(
            build_embeddings(settings.embedding_model, api_key, settings.embedding_api_base)
        )
        if embeddings
        else None
    )
    index = SnapshotShortlistIndex()
    return (
        build_live_context_classifier(
            ModelRegistry(api_key),
            StaticPrompts(load_prompts()),
            index,
            model_observer=observer,
            effort=effort,
            shortlist_items=shortlist,
            window_tokens=window,
            vectors=cache,
        ),
        cache,
        index,
    )


async def _one(
    payload: dict[str, Any],
    *,
    arm: str,
    kind: str,
    create_every: int,
    tokenizer: TiktokenCodec,
    live: Any,
    index: SnapshotShortlistIndex,
) -> dict[str, Any]:
    token_threshold, time_threshold = _ARMS[arm]
    utterances = [
        Utterance(text=item["text"], finalized_after_ms=int(item["finalized_after_ms"]))
        for item in payload["utterances"]
    ]
    if kind == "live":
        counter = itertools.count()
        session = payload["session"]

        async def classify(snapshot: ClassificationSnapshot) -> ClassificationResult:
            result = await live.classify(
                index.mirror(snapshot), run_key=f"{session}_{next(counter)}"
            )
            assert isinstance(result, ClassificationResult)
            return result

        target: Any = classify
    else:
        target = FakeClassifier(create_every=create_every)

    report = await replay_session(
        utterances,
        target,
        tokenizer=tokenizer,
        token_threshold=token_threshold,
        time_threshold_seconds=time_threshold,
    )
    return {
        "session": payload["session"],
        "arm": arm,
        "classifier": kind,
        "tokenThreshold": token_threshold,
        "timeThresholdSeconds": time_threshold,
        "utterances": report.utterances,
        **_summary(report, tokenizer),
        "deltas": _delta_rows(report),
        "drops": _drop_rows(report),
        "finalCandidates": [
            {
                "ordinal": item.ordinal,
                "kind": item.kind.value,
                "status": item.status.value,
                "revision": item.revision,
                "content": item.content,
            }
            for item in report.final_candidates
        ],
    }


async def _run(
    arm: str,
    kind: str,
    limit: int | None,
    create_every: int,
    concurrency: int,
    effort: Effort | None,
    embeddings: bool,
    shortlist: int | None,
    window: int | None,
) -> None:
    tokenizer = TiktokenCodec()
    commit = _commit()
    payloads = [json.loads(line) for line in sys.stdin if line.strip()]
    if limit is not None:
        payloads = payloads[:limit]

    usage = LiveUsage()
    live, vectors, index = (
        _live_classifier(usage, effort, embeddings, shortlist, window)
        if kind == "live"
        else (None, None, SnapshotShortlistIndex())
    )
    gate = asyncio.Semaphore(concurrency)

    async def guarded(payload: dict[str, Any]) -> dict[str, Any]:
        async with gate:
            return await _one(
                payload,
                arm=arm,
                kind=kind,
                create_every=create_every,
                tokenizer=tokenizer,
                live=live,
                index=index,
            )

    for done in asyncio.as_completed([guarded(payload) for payload in payloads]):
        record = await done
        record["heymoaAi"] = commit
        print(json.dumps(record, ensure_ascii=False, sort_keys=True), flush=True)

    if kind == "live":
        print(
            json.dumps(
                {
                    "record": "usage",
                    "arm": arm,
                    "heymoaAi": commit,
                    # 팔을 구분하는 값입니다. 안 실으면 강도가 다른 두 회차가 파일에서
                    # 똑같아 보입니다.
                    "effort": (effort or LIVE_CONTEXT_NODE.effort).value,
                    # 의미 축이 돌았는지입니다. 안 실으면 두 축으로 잰 회차와 세 축으로 잰
                    # 회차가 파일에서 똑같아 보입니다.
                    "embeddings": embeddings,
                    # `or` 로 쓰면 0 이 기본값으로 찍힙니다. WINDOW 를 뺀 팔이 300 짜리
                    # 팔과 파일에서 똑같아 보입니다.
                    "shortlistItems": (
                        ClassificationPolicy().max_shortlist_items
                        if shortlist is None
                        else shortlist
                    ),
                    "windowTokens": (
                        ClassificationPolicy().max_window_tokens if window is None else window
                    ),
                    # 임베딩은 cycle 마다 도는 별도 네트워크 호출인데 지금까지 아무도
                    # 재지 않았습니다. 표본을 그대로 싣고 백분위는 온톨로지가 냅니다.
                    # **cycle 이 기다리는 것은 질의 하나뿐입니다** — 후보·배치 임베딩은
                    # 피드 worker 가 cycle 밖에서 채우므로 여기 안 실립니다.
                    "embeddingQueryMsSamples": list(vectors.query_ms) if vectors else [],
                    **usage.report(),
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
            flush=True,
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arm", choices=sorted(_ARMS), default="A")
    parser.add_argument("--classifier", choices=("fake", "live"), default="fake")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--create-every", type=int, default=3)
    parser.add_argument(
        "--effort",
        choices=[item.value for item in Effort],
        default=None,
        help="추론 강도를 덮어씁니다. 안 주면 배포값입니다",
    )
    parser.add_argument(
        "--shortlist",
        type=int,
        default=None,
        help="모델에게 보일 후보 수를 덮어씁니다. 슬롯 enum 상한도 함께 움직입니다",
    )
    parser.add_argument(
        "--window",
        type=int,
        default=None,
        help="WINDOW 토큰 예산을 덮어씁니다. 제값을 내는 입력의 대부분입니다",
    )
    parser.add_argument(
        "--no-embeddings",
        action="store_true",
        help="의미 축을 끕니다. 3축 중 하나를 뺀 팔을 만들 때만 씁니다",
    )
    parser.add_argument("--concurrency", type=int, default=1)
    args = parser.parse_args()
    asyncio.run(
        _run(
            args.arm,
            args.classifier,
            args.limit,
            args.create_every,
            args.concurrency,
            Effort(args.effort) if args.effort else None,
            not args.no_embeddings,
            args.shortlist,
            args.window,
        )
    )


if __name__ == "__main__":
    main()
