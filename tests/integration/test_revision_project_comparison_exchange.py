import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from langchain_core.messages import HumanMessage

from heymoa.infrastructure.container.lanes import build_analysis_running, build_project_analysis
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.app import app_with
from tests.doubles.assembly import _FixedRegistry
from tests.factories.policies import POOL
from tests.integration import test_ready_project_comparison_exchange as ready
from tests.integration.test_project_summary_exchange import CountedModel

factory = ready.factory
comparison_meeting = ready.comparison_meeting
ready_factory = ready.ready_factory
EXCHANGE = Path(__file__).parents[1] / "fixtures/project_analysis/revision_comparison_exchange"


@pytest.fixture
def comparison_source() -> Path:
    return EXCHANGE / "request.json"


def output(revision: int) -> dict[str, Any]:
    result = ready.mentions()
    result["relations"][0]["target"]["revision"] = revision
    result["updates"][0]["target"]["revision"] = revision
    return result


def assert_result(raw: bytes, payload: dict[str, Any]) -> None:
    body = json.loads(raw)
    assert body["outcome"] == "SUCCEEDED", body
    relation = body["result"]["relations"][0]
    meeting, project = payload["inputs"]["meeting"], payload["inputs"]["project"]
    assert relation["source"] == meeting["reviewSnapshot"]["items"][0]["reference"]
    assert relation["target"] == project["items"][0]["reference"]
    assert relation["citations"] == [meeting["utterances"][0]["id"]]
    assert relation["approvedEvidence"] == [project["evidence"][0]["id"]]
    assert body["result"]["updates"] == [
        {
            "target": relation["target"],
            "support": [{"item": relation["source"], "citations": relation["citations"]}],
        }
    ]


# 전후 접수와 역순 재전달을 같은 서비스에서 검증하기 위해 왕복을 한 테스트에 둡니다.
async def test_승인_수정_전후_입력과_각_보관_결과를_분리합니다(
    ready_factory: Any, tmp_path: Path
) -> None:
    originals = [(EXCHANGE / name).read_bytes() for name in ("before-request.json", "request.json")]
    payloads = [json.loads(raw) for raw in originals]
    assert payloads[0]["inputs"]["meeting"] == payloads[1]["inputs"]["meeting"]
    model = CountedModel(output(1))
    callbacks: list[bytes] = []
    rendered = []
    responses = []

    def receive(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        source = next(p for p in payloads if p["requestId"] == body["requestId"])
        assert str(request.url) == source["callbackUrl"]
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
            for index in (0, 1, 1, 0):
                model.output = output(index + 1)
                responses.append(
                    await client.post(
                        "/internal/v1/project-analyses",
                        content=originals[index],
                        headers={"Content-Type": "application/json"},
                    )
                )
                if len(responses) <= 2:
                    message = next(m for m in model.messages if isinstance(m, HumanMessage))
                    assert isinstance(message.content, str)
                    rendered.append(json.loads(message.content)["project"])

    assert ([r.status_code for r in responses], len(callbacks), model.calls) == (
        [202, 202, 200, 200],
        4,
        2,
    )
    assert [p["approval_version"] for p in rendered] == [2, 3]
    assert [p["items"][0]["revision"] for p in rendered] == [1, 2]
    assert [p["items"][0]["content"] for p in rendered] == [
        p["inputs"]["project"]["items"][0]["content"] for p in payloads
    ]
    assert [r["kind"] for r in rendered[0]["relations"]] == ["CONTEXT_FOR"]
    assert rendered[1]["relations"] == []
    assert callbacks[0] == callbacks[3]
    assert callbacks[1] == callbacks[2]
    assert responses[0].json()["inputVersion"] != responses[1].json()["inputVersion"]
    for index, name in enumerate(("before", "after")):
        assert_result(callbacks[index], payloads[index])
        body = json.loads(callbacks[index])
        assert responses[index].json()["inputVersion"] == body["inputVersion"]
        assert responses[3 - index].json()["resultVersion"] == body["resultVersion"]
        for suffix, raw in (
            ("callback", callbacks[index]),
            ("receipt", responses[index].content),
            ("terminal-receipt", responses[3 - index].content),
        ):
            (tmp_path / f"{name}.{suffix}.json").write_bytes(raw)
    print(f"revision_comparison_exchange={tmp_path}")


@pytest.mark.parametrize("stale_area", ["relations", "updates"])
async def test_승인_수정_후_옛_revision_출력은_실패로_보관하고_재전달합니다(
    ready_factory: Any, stale_area: str
) -> None:
    original = (EXCHANGE / "request.json").read_bytes()
    payload = json.loads(original)
    assert payload["inputs"]["project"]["items"][0]["reference"]["revision"] == 2
    stale_output = output(2)
    stale_output[stale_area][0]["target"]["revision"] = 1
    model = CountedModel(stale_output)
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
            accepted = await client.post(
                "/internal/v1/project-analyses",
                content=original,
                headers={"Content-Type": "application/json"},
            )
            model.output = output(2)
            terminal = await client.post(
                "/internal/v1/project-analyses",
                content=original,
                headers={"Content-Type": "application/json"},
            )
    body = json.loads(callbacks[0])
    assert (
        accepted.status_code,
        terminal.status_code,
        model.calls,
        len(callbacks),
        callbacks[0] == callbacks[1],
        body["outcome"],
        (body["error"] or {}).get("code"),
        body["result"],
        body["resultVersion"],
        (terminal.json()["error"] or {}).get("code"),
        terminal.json()["runId"],
    ) == (
        202,
        200,
        1,
        2,
        True,
        "FAILED",
        "INVALID_OUTPUT",
        None,
        None,
        "INVALID_OUTPUT",
        body["runId"],
    )
