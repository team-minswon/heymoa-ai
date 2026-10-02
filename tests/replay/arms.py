"""도입 전후와 리트리버 조건을 실제 회의로 재는 재생입니다.

`lane.py` 의 lane 재생 위에 운영 조립을 그대로 올립니다 — 색인은 Postgres(`PgProposalIndex`,
표면형·의미·되살리기 축)와 게이트웨이 임베딩, 판정자는 Jev, 관계는 `RelationStage` 입니다.
서버 자리만 벤치마크 원장과 메모리 관계 이력입니다. cycle 마다 모델에게 보인 후보·낸 변경·
버린 사유·관계 사건을 적어 조건끼리 맞댈 수 있게 합니다.

    DATABASE_URL=postgresql+psycopg://…/replay \\
    uv run python -m tests.replay.arms --arm after < sessions.jsonl > after.jsonl
"""

import argparse
import asyncio
import json
import sys
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import httpx

from heymoa.application.dto.json_value import JsonValue
from heymoa.application.dto.live import ClassificationResult, LiveSnapshot
from heymoa.application.dto.live.dispatch import ApplyResult
from heymoa.application.dto.relations import RelationQuery
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.judge import JudgeQuestion, PropositionJudge
from heymoa.application.interfaces.relations import RelationJudge, RelationLedger
from heymoa.application.services.relations.stage import RelationStage
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.relation_lifecycle import (
    RelationEvent,
    RelationStatus,
    fold_relation_events,
)
from heymoa.infrastructure.agent.live.classifier import build_live_context_classifier
from heymoa.infrastructure.agent.live.inputs.vectors import QueryVectors
from heymoa.infrastructure.agent.live.relations.jev_judge import JevRelationJudge
from heymoa.infrastructure.agent.live.relations.judge import LiveRelationJudge
from heymoa.infrastructure.config.settings import DatabaseSettings, LlmSettings
from heymoa.infrastructure.llm.decisions import JevDecisions
from heymoa.infrastructure.llm.embeddings import build_embeddings
from heymoa.infrastructure.llm.prompts import PromptSource, ResolvedPrompt, StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.persistence.engine import create_engine, create_session_factory
from heymoa.infrastructure.persistence.search import PgProposalIndex
from heymoa.infrastructure.persistence.search.units import PgTranscriptUnits
from heymoa.infrastructure.policies.live import configured_model_version
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.live_progress import FakeLiveProgressRepository
from tests.factories.policies import BUDGET, POOL
from tests.replay import lane
from tests.replay.cli import LiveUsage
from tests.replay.session import Utterance

__all__ = ["ARMS", "RecordingPrompts"]

ARMS: dict[str, dict[str, Any]] = {
    # 도입 전: 운영 게이트 150/15, 운영 리트리버, 거름 없음, 관계는 LLM(실험 기준선과 같은 판정자).
    "before": {"gate": (150, 15.0), "answer_rule": False, "judge": False, "relations": "llm"},
    # 도입 후: 게이트 150/30, 답변 규칙 ＋ Jev 필터, 관계는 Jev.
    "after": {"gate": (150, 30.0), "answer_rule": True, "judge": True, "relations": "jev"},
    # 운영 배포 그대로입니다. 지금 운영(전)과 이번 배포(후) 모두 관계 스위치가 꺼져 있습니다.
    "deploy-before": {
        "gate": (150, 15.0),
        "answer_rule": False,
        "judge": False,
        "relations": "off",
    },
    "deploy-after": {"gate": (300, 20.0), "answer_rule": True, "judge": True, "relations": "off"},
    # 두 단계(APP-773): 운영 배포에서 Jev 거름 대신 정밀 판정 모델이 새 결정·할 일·현안을 다시 봅니다.
    "two-stage": {
        "gate": (300, 20.0),
        "answer_rule": True,
        "judge": False,
        "relations": "off",
        "precision": True,
    },
    # 조용함 게이트(APP-761): 두 단계 위에 발화가 끊기면 시간 상한을 기다리지 않고 섭니다.
    "quiet-3": {
        "gate": (300, 20.0),
        "quiet": 3.0,
        "answer_rule": True,
        "judge": False,
        "relations": "off",
        "precision": True,
    },
    "quiet-6": {
        "gate": (300, 20.0),
        "quiet": 6.0,
        "answer_rule": True,
        "judge": False,
        "relations": "off",
        "precision": True,
    },
    # 도입 후에서 거름만 끈 조건입니다. 게이트와 거름의 몫을 가릅니다.
    "after-nofilter": {
        "gate": (150, 30.0),
        "answer_rule": False,
        "judge": False,
        "relations": "jev",
    },
    # 거름을 인사이트·현황에만 거는 조건입니다. 결정·할 일·이슈는 거르지 않습니다.
    "after-core": {
        "gate": (150, 30.0),
        "answer_rule": True,
        "judge": True,
        "relations": "jev",
        "screened_kinds": ["INSIGHT", "STATUS_REPORT"],
    },
    # 리트리버 조건(도입 후 위). 식별자만 = 지금까지의 실험 재생이 쓰던 순위입니다.
    "r-identifier": {
        "gate": (150, 30.0),
        "answer_rule": True,
        "judge": True,
        "relations": "jev",
        "retrieval": {"surface_weight": 0.0, "semantic_weight": 0.0, "revival_weight": 0.0},
    },
    "r-semantic": {
        "gate": (150, 30.0),
        "answer_rule": True,
        "judge": True,
        "relations": "jev",
        "retrieval": {"semantic_weight": 2.0, "identifier_weight": 0.5},
    },
    "r-no-identifier": {
        "gate": (150, 30.0),
        "answer_rule": True,
        "judge": True,
        "relations": "jev",
        "retrieval": {"identifier_weight": 0.0},
    },
    "r-k20": {
        "gate": (150, 30.0),
        "answer_rule": True,
        "judge": True,
        "relations": "jev",
        "retrieval": {"rrf_k": 20},
    },
}


class RecordingPrompts(PromptSource):
    """부른 프롬프트의 이름별 본문 식별자(`sha256:…`)를 모읍니다.

    배포된 코드의 프롬프트와 같은 본문으로 쟀는지 나중에 대조하려고 남깁니다. 대조는 하지 않습니다.
    """

    def __init__(self, source: PromptSource) -> None:
        self._source = source
        self.versions: dict[str, str] = {}

    async def resolve(self, name: str) -> ResolvedPrompt:
        resolved = await self._source.resolve(name)
        self.versions[name] = resolved.version
        return resolved


@dataclass(slots=True)
class _Meter:
    """호출 수와 지연을 셉니다."""

    calls: int = 0
    errors: int = 0
    ms: list[int] = field(default_factory=list)


class _MeteredJudge(PropositionJudge):
    def __init__(self, inner: PropositionJudge, meter: _Meter) -> None:
        self._inner = inner
        self._meter = meter

    async def score(
        self, state: Mapping[str, JsonValue], questions: Sequence[JudgeQuestion]
    ) -> Mapping[str, float]:
        self._meter.calls += 1
        started = time.perf_counter()
        try:
            return await self._inner.score(state, questions)
        except Exception:
            self._meter.errors += 1
            raise
        finally:
            self._meter.ms.append(round((time.perf_counter() - started) * 1000))


class _MeteredRelations(RelationJudge):
    def __init__(self, inner: RelationJudge, meter: _Meter) -> None:
        self._inner = inner
        self._meter = meter

    async def judge_relations(self, query: RelationQuery) -> Mapping[str, Sequence[int]]:
        self._meter.calls += 1
        started = time.perf_counter()
        try:
            return await self._inner.judge_relations(query)
        except Exception:
            self._meter.errors += 1
            raise
        finally:
            self._meter.ms.append(round((time.perf_counter() - started) * 1000))


class _Ledger(RelationLedger):
    def __init__(self) -> None:
        self.events: dict[Tsid, list[RelationEvent]] = {}

    async def load_events(self, note_id: Tsid) -> tuple[RelationEvent, ...]:
        return tuple(self.events.get(note_id, ()))

    async def append_events(
        self, note_id: Tsid, expected_length: int, events: Sequence[RelationEvent]
    ) -> None:
        self.events.setdefault(note_id, []).extend(events)


@dataclass(slots=True)
class _Recorder:
    """cycle 마다 모델에게 보인 후보와 낸 변경을 적습니다. 서버 자리에서 부릅니다."""

    cycles: list[dict[str, Any]] = field(default_factory=list)

    def record(
        self, snapshot: LiveSnapshot, result: ClassificationResult, closed: ApplyResult
    ) -> None:
        shown = [item.proposal.id.to_string() for item in result.model_input.proposals]
        open_before = {p.id.to_string(): p for p in snapshot.proposals if not p.closed}
        self.cycles.append(
            {
                "from": snapshot.from_sequence,
                "to": snapshot.to_sequence,
                "openBefore": len(open_before),
                "shown": shown,
                "channels": dict(
                    Counter(item.channel.value for item in result.model_input.proposals)
                ),
                "applied": closed.status.value,
                "changes": [
                    {
                        "op": change.operation.value,
                        "kind": change.kind.value if change.kind else None,
                        "content": change.content,
                        "target": change.target.id.to_string() if change.target else None,
                        "targetKind": change.target.kind.value if change.target else None,
                        "targetContent": change.target.content if change.target else None,
                        "targetLastEvidence": change.target.last_evidence_sequence
                        if change.target
                        else None,
                        "evidence": [c.utterance.sequence for c in change.citations],
                    }
                    for change in result.changes
                ],
                "drops": [drop.reason.value for drop in result.drops],
                "openContents": [
                    {"id": pid, "kind": p.kind.value, "content": p.content}
                    for pid, p in open_before.items()
                ],
            }
        )


async def _run(arm_name: str, limit: int | None, concurrency: int) -> None:
    arm = ARMS[arm_name]
    policies = load_policies()
    settings = LlmSettings()
    api_key = settings.api_key.get_secret_value()
    embeddings = build_embeddings(
        policies.gateway.embedding, api_key, settings.base_url, policies.gateway.allowed_providers
    )
    engine = create_engine(DatabaseSettings().url, POOL, BUDGET)
    sessions = create_session_factory(engine)
    index = PgProposalIndex(sessions, embeddings, policies.indexing.revival_batches)
    usage = LiveUsage()
    prompts = RecordingPrompts(StaticPrompts(policies.prompt_fallbacks))
    registry = ModelRegistry(
        api_key,
        settings.base_url,
        timeout_seconds=policies.gateway.request_timeout_seconds,
        providers=policies.gateway.allowed_providers,
    )
    classifier = build_live_context_classifier(
        registry,
        prompts,
        policies.live.context,
        index,
        window_lines=policies.live.max_context_segments,
        model_observer=usage,
        vectors=QueryVectors(embeddings),
        retrieval={**policies.live.retrieval.model_dump(), **arm.get("retrieval", {})},
        precision=policies.live.precision_judge if arm.get("precision") else None,
    )
    origin = urlsplit(settings.base_url)
    jev_client = httpx.AsyncClient(
        base_url=f"{origin.scheme}://{origin.netloc}",
        headers={"Authorization": f"Bearer {api_key}"},
    )
    jev = JevDecisions(
        jev_client,
        model=policies.live.judge.model,
        timeout_seconds=policies.lane.judge_timeout_seconds,
    )
    filter_meter, relation_meter = _Meter(), _Meter()
    judge = _MeteredJudge(jev, filter_meter) if arm["judge"] else None
    judgement = policies.live.judge.model_copy(
        update={
            "answer_rule": arm["answer_rule"],
            "screened_kinds": frozenset(ProposalKind(k) for k in arm["screened_kinds"])
            if "screened_kinds" in arm
            else None,
        }
    )
    ledger = _Ledger()
    relation_judge: RelationJudge
    if arm["relations"] == "jev":
        relation_judge = JevRelationJudge(
            _MeteredJudge(jev, _Meter()), threshold=policies.relations.judge_threshold
        )
    else:
        spec = policies.live.context
        relation_judge = LiveRelationJudge(
            registry.chat_model(spec, max_retries=0, output_token_limit=spec.output_token_limit),
            configured_model_version(spec),
            policies.relations,
        )
    relations = (
        None
        if arm["relations"] == "off"
        else RelationStage(
            ledger,
            FakeLiveProgressRepository(),
            _MeteredRelations(relation_judge, relation_meter),
            policies.relations,
            index,
            policies.live.retrieval.model_copy(update=arm.get("retrieval", {})),
        )
    )
    token_threshold, time_threshold = arm["gate"]
    payloads = [json.loads(line) for line in sys.stdin if line.strip()]
    if limit is not None:
        payloads = payloads[:limit]
    gate = asyncio.Semaphore(concurrency)

    async def one(payload: dict[str, Any]) -> dict[str, Any]:
        async with gate:
            recorder = _Recorder()
            report = await lane.replay_through_lane(
                payload["session"],
                [Utterance(i["text"], int(i["finalized_after_ms"])) for i in payload["utterances"]],
                classifier,
                token_threshold=token_threshold,
                time_threshold_seconds=time_threshold,
                quiet_seconds=arm.get("quiet"),
                index=index,
                units=PgTranscriptUnits(sessions),
                judge=judge,
                judgement=judgement,
                relations=relations,
                recorder=recorder,
            )
            events = ledger.events.get(report.note_id, []) if report.note_id else []
            edges = [
                {"source": e.source, "target": e.target, "kind": e.kind, "status": s.status.value}
                for e, s in fold_relation_events(events).items()
            ]
            return {
                "arm": arm_name,
                **report.to_json(),
                "cycleLog": recorder.cycles,
                "finalProposals": report.final,
                "edges": edges,
                "proposedEdges": sum(
                    1 for e in edges if e["status"] == RelationStatus.PROPOSED.value
                ),
            }

    for done in asyncio.as_completed([one(p) for p in payloads]):
        print(json.dumps(await done, ensure_ascii=False, sort_keys=True), flush=True)
    print(
        json.dumps(
            {
                "record": "usage",
                "arm": arm_name,
                "prompts": dict(sorted(prompts.versions.items())),
                "llm": {
                    call: {
                        "calls": item.calls,
                        "errors": item.errors,
                        "inputTokens": item.input_tokens,
                        "outputTokens": item.output_tokens,
                        "cacheReadTokens": item.cache_read_tokens,
                        "cacheWriteTokens": item.cache_write_tokens,
                        "msSamples": item.samples,
                    }
                    for call, item in usage.by_call.items()
                },
                "jevFilter": {
                    "calls": filter_meter.calls,
                    "errors": filter_meter.errors,
                    "ms": filter_meter.ms,
                },
                "relationJudge": {
                    "calls": relation_meter.calls,
                    "errors": relation_meter.errors,
                    "ms": relation_meter.ms,
                },
            }
        ),
        flush=True,
    )
    await jev_client.aclose()
    await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arm", choices=sorted(ARMS), required=True)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--concurrency", type=int, default=3)
    args = parser.parse_args()
    asyncio.run(_run(args.arm, args.limit, args.concurrency))


if __name__ == "__main__":
    main()
