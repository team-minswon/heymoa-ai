"""방금 확정된 결정·할 일이 다음 회의 분석의 프로젝트 대비 후보에 잡히는지 봅니다 — 실물 pgvector + 진짜 임베딩.

`cases/project_relations.json` 의 프로젝트 항목에 무관한 항목(`distractors`)을 더해 색인에 심고, 운영과
같은 `ProjectCandidateService` 로 회의 명제마다 후보를 고릅니다. 기대 쌍 전부(`required` 무관)의 도착 항목이
그 명제의 후보에 들었는지를 셉니다. 저장된 관계로 넓히는 단계는 관계가 없는 대역으로 건너뜁니다.

돈은 임베딩만 듭니다. `-m eval` 과 `LLM_API_KEY` 가 있어야 돌고, 스키마 fixture 가 pgvector 를 세웁니다.
명제별 후보는 `.cache/eval/meeting_project_candidates.json` 에 남깁니다. 문턱은 첫 측정 값에서 정했습니다.
"""

import asyncio
import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import text

from benchmarks.meeting.cases import read_meeting_input
from heymoa.application.dto.knowledge_graph import GraphTraversalDto, TraversalResultDto
from heymoa.application.dto.project_analysis.input import ApprovedItemDto, ApprovedReferenceDto
from heymoa.application.dto.project_knowledge import (
    KnowledgeChangesDto,
    KnowledgeChangesReadDto,
    KnowledgeReaderDto,
)
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.services.project_analysis.project_candidate_service import (
    ProjectCandidateService,
)
from heymoa.application.services.project_analysis.project_index_sync_service import (
    ProjectIndexSyncService,
)
from heymoa.domain.value_objects.knowledge_graph import TraversalOutcome
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.task import TaskStatus
from heymoa.infrastructure.connections.embeddings import build_embeddings_source
from heymoa.infrastructure.observability.analysis.project_candidates import (
    ProjectCandidatesObserver,
)
from heymoa.infrastructure.persistence.search import ProjectKnowledgeDao
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.runtime import Settings
from tests.doubles.database import database_for
from tests.evaluation.execution import require_api_key

TESTS_ROOT = Path(__file__).resolve().parents[2]
CASES: dict[str, Any] = json.loads(
    (Path(__file__).parent / "cases" / "project_relations.json").read_text(encoding="utf-8")
)
RECORD_PATH = TESTS_ROOT.parent / ".cache/eval/meeting_project_candidates.json"
READER = KnowledgeReaderDto(Tsid(1), Tsid(2))
APPROVAL_VERSION = 1

CANDIDATE_RECALL_FLOOR = 1.0
"""첫 측정(2026-09-12, 후보 5·문턱 표면형 0.1·의미 0.3) 값입니다. 기대 쌍 20건 중 20건이 후보에 듦."""


@dataclass(frozen=True, slots=True)
class _Hit:
    project: str
    source: str
    target: str
    candidates: tuple[str, ...]

    def is_hit(self) -> bool:
        return self.target in self.candidates


class _Knowledge:
    """골든 셋 항목 전부를 한 쪽 변경분으로 돌려주는 서버 대역입니다."""

    def __init__(self, items: tuple[ApprovedItemDto, ...]) -> None:
        self._items = items

    async def read_changes(
        self, reader: KnowledgeReaderDto, query: KnowledgeChangesReadDto
    ) -> KnowledgeChangesDto:
        return KnowledgeChangesDto(APPROVAL_VERSION, self._items, (), None)


class _NoRelations:
    """저장된 관계가 없는 프로젝트입니다. 후보를 넓히지 않습니다."""

    async def traverse(
        self, reader: KnowledgeReaderDto, request: GraphTraversalDto
    ) -> TraversalResultDto:
        return TraversalResultDto(
            request.approval_version, TraversalOutcome.NO_RELATIONS, (), (), (), 1, 1, 1, 1
        )


def _approved_item(target: dict[str, Any]) -> ApprovedItemDto:
    kind = ProposalKind(target["kind"])
    return ApprovedItemDto(
        ApprovedReferenceDto(Tsid(target["id"]), 1),
        kind,
        target["content"],
        True,
        TaskStatus.OPEN if kind is ProposalKind.ACTION_ITEM else None,
        None,
        None,
        (),
    )


def _items(number: int, case: dict[str, Any]) -> tuple[ApprovedItemDto, ...]:
    distractors = tuple(
        _approved_item(
            {"id": 90_000 + number * 100 + index, "kind": "DECISION", "content": content}
        )
        for index, content in enumerate(CASES["distractors"])
    )
    return (*(_approved_item(target) for target in case["targets"]), *distractors)


async def _collect(database_url: str) -> tuple[_Hit, ...]:
    settings = Settings.from_env()
    policies = load_policies()
    policy = policies.meeting_analysis.project_candidates
    database = database_for(database_url)
    try:
        with database.engine.begin() as connection:
            connection.execute(text("TRUNCATE project_knowledge_index, project_knowledge_versions"))
        index = ProjectKnowledgeDao(
            database,
            build_embeddings_source(
                settings.llm, policies, http=httpx.AsyncClient(), sync_http=httpx.Client()
            ),
            policy.index_embedding_batch,
        )
        hits: list[_Hit] = []
        for number, case in enumerate(CASES["projects"], 1):
            items = _items(number, case)
            contents = {item.reference: item.content for item in items}
            candidates = ProjectCandidateService(
                ProjectIndexSyncService(_Knowledge(items), index, policy.index_conflict_attempts),
                index,
                _NoRelations(),
                policy,
                ProjectCandidatesObserver(),
            )
            meeting = replace(
                read_meeting_input(TESTS_ROOT / case["input"]),
                project_id=Tsid(9_000 + number),
                approval_version=APPROVAL_VERSION,
            )
            collected = await candidates.collect_targets(READER, meeting)
            chosen = {source.proposal.id: source.candidates for source in collected.sources}
            hits.extend(
                _Hit(
                    Path(case["input"]).stem,
                    expected["source"],
                    contents[ApprovedReferenceDto(Tsid(expected["target"]), 1)],
                    tuple(
                        contents[reference] for reference in chosen[parse_tsid(expected["source"])]
                    ),
                )
                for expected in case["expect"]
            )
        return tuple(hits)
    finally:
        database.engine.dispose()


@pytest.fixture(scope="session")
def candidate_hits(request: pytest.FixtureRequest) -> tuple[_Hit, ...]:
    """색인을 한 번 심고 전부 고릅니다. `schema` 는 키를 확인한 뒤에 당겨 씁니다.

    인자로 받으면 키도 docker 도 없는 환경에서 키 검사보다 먼저 컨테이너를 띄웁니다.
    """
    require_api_key(Settings.from_env().llm.api_key.get_secret_value())
    schema: str = request.getfixturevalue("schema")
    hits = asyncio.run(_collect(schema))
    RECORD_PATH.parent.mkdir(parents=True, exist_ok=True)
    RECORD_PATH.write_text(
        json.dumps(
            {
                "recall": sum(hit.is_hit() for hit in hits) / len(hits),
                "hits": [_as_dict(hit) for hit in hits],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return hits


def _as_dict(hit: _Hit) -> dict[str, Any]:
    return {
        "project": hit.project,
        "source": hit.source,
        "target": hit.target,
        "hit": hit.is_hit(),
        "candidates": list(hit.candidates),
    }


def test_기대_쌍의_도착_항목이_출발_명제의_후보에_듭니다(candidate_hits: tuple[_Hit, ...]) -> None:
    missed = [hit for hit in candidate_hits if not hit.is_hit()]
    recall = 1 - len(missed) / len(candidate_hits)
    assert recall >= CANDIDATE_RECALL_FLOOR, missed
