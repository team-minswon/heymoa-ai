"""실제 조립·Postgres·Valkey로 요청별 언어와 승인 재개를 확인합니다."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any, cast

import httpx
import pytest
import redis.asyncio as valkey
from langchain_core.messages import AIMessage, ToolCall

from heymoa.application.services.chat.turn_run_service import TurnRunService
from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.container.adapters import build_proposal_search, build_search
from heymoa.infrastructure.container.lanes.chat import build_chat, english_failures
from heymoa.infrastructure.container.shared import build_knowledge_index
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.persistence.checkpoints.checkpoint_saver import PgCheckpointSaver
from heymoa.infrastructure.persistence.checkpoints.turn_fence import PgTurnFence
from heymoa.infrastructure.persistence.valkey.turn_stream import ValkeyTurnStream
from heymoa.infrastructure.policies.loading import load_languages
from heymoa.presentation.app import create_app
from heymoa.presentation.app_state import AppState
from heymoa.presentation.internal_auth import InternalAuth
from heymoa.presentation.schemas.events import entry_of
from tests.doubles.assembly import FakeEmbeddings, _FixedRegistry
from tests.doubles.database import database_for, registry_for
from tests.integration.conftest import (
    VALKEY_URL_KEY,
    ScriptedChatModel,
    _Server,
    new_turn_id,
    turn_frames,
)
from tests.unit.infrastructure.container.test_shared_clients import SETTINGS

CHAT = "0K9LANG000001"


@asynccontextmanager
async def _app(database_url: str, valkey_url: str, model: ScriptedChatModel) -> AsyncGenerator[Any]:
    database = database_for(database_url)
    embeddings = FakeEmbeddings()
    registry = registry_for(database, embeddings)
    stream = valkey.Redis.from_url(valkey_url, decode_responses=True)
    bundles = load_languages()
    ko = bundles[Language.KO]
    async with httpx.AsyncClient(
        base_url="http://server", transport=httpx.MockTransport(_Server())
    ) as server:
        languages = {
            language: (bundle, StaticPrompts(bundle.prompt_fallbacks))
            for language, bundle in bundles.items()
        }
        searches = (
            build_search(registry),
            build_proposal_search(registry),
            build_knowledge_index(ko, registry),
        )
        state = AppState(
            chat=build_chat(
                SETTINGS,
                ko,
                stream,
                server,
                _FixedRegistry(model),
                searches,
                PgCheckpointSaver(database),
                registry.get(PgTurnFence),
                languages=languages,
            ),
            turns=TurnRunService(
                ValkeyTurnStream(stream, ttl_seconds=600, maxlen=20_000),
                entry_of,
                turn_timeout_seconds=30,
                english_failures=english_failures(languages),
            ),
            prompts=cast(Any, None),
            titles=cast(Any, None),
            internal_search=cast(Any, None),
            auth=InternalAuth(),
        )

        app = create_app((), lambda: state)
        setattr(app.state, VALKEY_URL_KEY, valkey_url)
        try:
            async with app.router.lifespan_context(app):
                yield app
        finally:
            await stream.aclose()
            database.engine.dispose()


def _body(language: str | None) -> dict[str, Any]:
    body: dict[str, Any] = {
        "workspaceId": "0WS0000000001",
        "turnId": new_turn_id(),
        "message": "Please summarize.",
        "noteIds": [],
        "projectIds": [],
        "toolCredentials": {},
    }
    if language is not None:
        body["language"] = language
    return body


async def test_언어_생략과_영어_한국어_전환이_실제_프롬프트를_고릅니다(
    checkpoint_db: str, valkey_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = ScriptedChatModel(replies=[AIMessage(content="Done.")], prompts=[], bound=[])
    async with _app(checkpoint_db, valkey_url, model) as app:
        from heymoa.infrastructure.agent.chatbot import runner as runner_module

        def no_rebuild(*args: Any, **kwargs: Any) -> Any:
            raise AssertionError("요청 중 그래프를 다시 조립했습니다")

        monkeypatch.setattr(runner_module, "build_agent_graph", no_rebuild)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            prefixes = []
            for at, language in enumerate((None, "en", "ko")):
                before = len(model.prompts)
                body = _body(language)
                response = await client.post(
                    f"/internal/v1/agent-chats/0K9LANG00000{at + 1}/messages", json=body
                )
                response.raise_for_status()
                await turn_frames(app, body["turnId"])
                assert len(model.prompts) > before
                prefixes.append(str(model.prompts[before][0].content))
    ko = load_languages()[Language.KO].prompt_fallbacks
    en = load_languages()[Language.EN].prompt_fallbacks
    assert (
        prefixes[0] == prefixes[2],
        prefixes[0] == prefixes[1],
        any(text[:80] in prefixes[1] for key, text in en.items() if key.startswith("chat/")),
        any(text[:80] in prefixes[0] for key, text in ko.items() if key.startswith("chat/")),
    ) == (True, False, True, True)


async def test_영어_세션의_승인_재개도_영어_프롬프트를_유지합니다(
    checkpoint_db: str, valkey_url: str
) -> None:
    model = ScriptedChatModel(
        replies=[
            AIMessage(
                content="",
                tool_calls=[
                    ToolCall(
                        name="handoff_github",
                        args={"intent": "issues", "task": "Create issue"},
                        id="h",
                    )
                ],
            ),
            AIMessage(
                content="",
                tool_calls=[
                    ToolCall(
                        name="github_create_issue",
                        args={"repo": "example/repo", "title": "Example"},
                        id="w",
                    )
                ],
            ),
            AIMessage(content="Cancelled as requested."),
        ],
        prompts=[],
        bound=[],
    )
    async with _app(checkpoint_db, valkey_url, model) as app:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            body = _body("en")
            body["toolCredentials"] = {"github": "test-token"}
            response = await client.post(f"/internal/v1/agent-chats/{CHAT}/messages", json=body)
            response.raise_for_status()
            frames = await turn_frames(app, body["turnId"])
            approval = next(frame for frame in frames if frame["event"] == "tool_approval_request")
            before = len(model.prompts)
            response = await client.post(
                f"/internal/v1/agent-chats/{CHAT}/approvals/{approval['approvalId']}/resolve",
                json={**body, "language": "en", "decision": "REJECTED"},
            )
            response.raise_for_status()
            resumed = await turn_frames(app, body["turnId"], after=approval["id"])
            assert any(frame["event"] == "message_end" for frame in resumed)
    english = load_languages()[Language.EN].prompt_fallbacks
    assert (
        english["providers/github"][:80] in str(model.prompts[before][0].content),
        english["chat/base"][:80] in str(model.prompts[-1][0].content),
    ) == (True, True)
