import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import delete

from heymoa.infrastructure.container.lanes import build_analysis_running, build_project_analysis
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.persistence.live.rows import (
    LiveContextAttemptRecord,
    LiveContextProgressRecord,
)
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.app import app_with
from tests.doubles.assembly import _FixedRegistry
from tests.factories.policies import POOL
from tests.integration import test_project_analysis_runs as storage
from tests.integration.test_project_summary_exchange import CountedModel

factory = storage.factory
SOURCE = (
    Path(__file__).parents[1] / "fixtures/project_analysis/ready_comparison_exchange/request.json"
)


@pytest.fixture
def comparison_source() -> Path:
    return SOURCE


@pytest.fixture
def comparison_meeting(comparison_source: Path) -> dict[str, Any]:
    meeting: dict[str, Any] = json.loads(comparison_source.read_bytes())["inputs"]["meeting"]
    return meeting


@pytest.fixture
async def ready_factory(factory: Any, comparison_meeting: dict[str, Any]) -> AsyncIterator[Any]:
    meeting = comparison_meeting
    note = meeting["noteId"]
    boundary = meeting["read"]["boundarySequence"]
    async with factory() as session, session.begin():
        session.add(
            LiveContextProgressRecord(
                note_id=note, watermark_sequence=boundary, boundary_sequence=boundary
            )
        )
        await session.flush()
        for fact in meeting["read"]["applies"]:
            session.add(
                LiveContextAttemptRecord(
                    run_key=fact["runId"],
                    note_id=note,
                    from_sequence=fact["fromSequence"],
                    to_sequence=fact["toSequence"],
                    status="PROCESSED",
                    retry_count=0,
                    republish_count=0,
                    payload=b"{}",
                )
            )
    try:
        yield factory
    finally:
        async with factory() as session, session.begin():
            await session.execute(
                delete(LiveContextAttemptRecord).where(LiveContextAttemptRecord.note_id == note)
            )
            await session.execute(
                delete(LiveContextProgressRecord).where(LiveContextProgressRecord.note_id == note)
            )


def mentions() -> dict[str, Any]:
    return {
        "relations": [
            {
                "source": {"number": 1, "revision": 1},
                "target": {"number": 1, "revision": 1},
                "kind": "MENTIONS",
                "judgment": "PROPOSED",
                "reason": "동일한 결정의 근거를 다시 확인했습니다.",
                "conditions": None,
                "citations": [1],
                "approved_evidence": [1],
            }
        ],
        "updates": [
            {
                "target": {"number": 1, "revision": 1},
                "support": [{"item": {"number": 1, "revision": 1}, "citations": [1]}],
                "content": None,
                "current": None,
                "task_status": None,
                "assignee": None,
                "due": None,
            }
        ],
        "additions": [],
        "limitations": ["합성 모델의 계약 왕복 검증입니다."],
        "unresolved": [],
    }


async def test_준비된_서버_원문에서_재언급_관계와_근거_추가를_보관합니다(
    ready_factory: Any, tmp_path: Path
) -> None:
    original = SOURCE.read_bytes()
    payload = json.loads(original)
    model = CountedModel(mentions())
    callbacks: list[bytes] = []

    def receive(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == payload["callbackUrl"]
        callbacks.append(request.content)
        return httpx.Response(204)

    policies = load_policies()
    engine = ready_factory.kw["bind"]
    async with httpx.AsyncClient(transport=httpx.MockTransport(receive)) as remote:
        service = build_project_analysis(
            policies,
            engine,
            remote,
            _FixedRegistry(model),
            StaticPrompts(policies.prompt_fallbacks),
            list,
            build_analysis_running(engine, policies.database, capacity=POOL.capacity),
        )
        app = app_with(project_analysis=service, origins=("http://localhost:8080",))
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://ai"
        ) as client:
            responses = [
                await client.post(
                    "/internal/v1/project-analyses",
                    content=original,
                    headers={"Content-Type": "application/json"},
                )
                for _ in range(2)
            ]
    assert ([r.status_code for r in responses], len(callbacks), model.calls) == ([202, 200], 2, 1)
    body = json.loads(callbacks[0])
    assert body["outcome"] == "SUCCEEDED", body
    relation = body["result"]["relations"][0]
    meeting, project = payload["inputs"]["meeting"], payload["inputs"]["project"]
    assert (
        relation["source"],
        relation["target"],
        relation["citations"],
        relation["approvedEvidence"],
    ) == (
        meeting["reviewSnapshot"]["items"][0]["reference"],
        project["items"][0]["reference"],
        [meeting["utterances"][0]["id"]],
        [project["evidence"][0]["id"]],
    )
    assert body["result"]["updates"] == [
        {
            "target": relation["target"],
            "support": [{"item": relation["source"], "citations": relation["citations"]}],
        }
    ]
    assert (callbacks[0] == callbacks[1], responses[1].json()["resultVersion"]) == (
        True,
        body["resultVersion"],
    )
    for name, raw in zip(
        ("callback.json", "receipt.json", "terminal-receipt.json"),
        (callbacks[0], responses[0].content, responses[1].content),
        strict=True,
    ):
        (tmp_path / name).write_bytes(raw)
    print(f"ready_comparison_exchange={tmp_path}")
