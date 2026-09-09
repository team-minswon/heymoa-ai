import threading
from types import SimpleNamespace

import anyio
import httpx
from fastapi import FastAPI

from heymoa.presentation.dependencies import (
    STATE_KEY,
    AnalyzeDep,
    ChatDep,
    MeetingAnalysisDep,
    ProjectAnalysisDep,
    TrustedOriginsDep,
    TurnRunsDep,
)


async def test_서비스_조회는_포화된_thread_pool을_기다리지_않습니다() -> None:
    app = FastAPI()
    names = ("analyze", "chat", "meeting_analysis", "project_analysis", "callback_origins", "turns")
    values = tuple(object() for _ in names)
    setattr(app.state, STATE_KEY, SimpleNamespace(**dict(zip(names, values, strict=True))))

    @app.get("/dependencies")
    async def dependencies(
        analyze: AnalyzeDep,
        chat: ChatDep,
        meeting: MeetingAnalysisDep,
        project: ProjectAnalysisDep,
        origins: TrustedOriginsDep,
        turns: TurnRunsDep,
    ) -> dict[str, bool]:
        actual = (analyze, chat, meeting, project, origins, turns)
        return {"same_services": all(a is b for a, b in zip(actual, values, strict=True))}

    entered, release = anyio.Event(), threading.Event()
    limiter = anyio.to_thread.current_default_thread_limiter()
    previous = limiter.total_tokens

    def occupy() -> None:
        anyio.from_thread.run_sync(entered.set)
        release.wait(5)

    limiter.total_tokens = 1
    try:
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(anyio.to_thread.run_sync, occupy)
            await entered.wait()
            try:
                with anyio.fail_after(1):
                    async with httpx.AsyncClient(
                        base_url="http://app", transport=httpx.ASGITransport(app)
                    ) as client:
                        response = await client.get("/dependencies")
                assert (response.status_code, response.json()) == (200, {"same_services": True})
            finally:
                release.set()
    finally:
        limiter.total_tokens = previous
