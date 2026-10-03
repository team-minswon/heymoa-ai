"""실제 모델로 도는 평가. 돈이 들고 결과가 매번 다릅니다.

`-m 'not eval'`이 기본이라 명시해야만 돕니다. 명시했는데 `LLM_API_KEY`가 없으면
건너뛰지 않고 실패합니다 — 조용한 초록이 가장 나쁩니다.
"""

from collections.abc import Awaitable, Callable, Iterator

import pytest

from benchmarks.chat.cases import ChatCase
from benchmarks.chat.run import TurnRun
from heymoa.infrastructure import observability
from heymoa.infrastructure.container import Settings
from tests.evaluation.chatbot.deployed import run_deployed
from tests.evaluation.execution import Once, require_api_key

# ── 챗봇 eval ────────────────────────────────────────────────────────────

RunChat = Callable[[ChatCase], Awaitable[list[TurnRun]]]


@pytest.fixture(scope="session")
def chat_settings() -> Settings:
    settings = Settings.from_env()
    require_api_key(settings.llm.api_key.get_secret_value())
    return settings


@pytest.fixture(scope="session")
def run_chat(chat_settings: Settings) -> Iterator[RunChat]:
    """케이스 하나를 한 번만 돌리고 결과를 캐시합니다. 다시 부르면 비용이 배로 듭니다.

    답을 만드는 일은 `chatbot/deployed.py`가 `benchmarks.chat.run`으로 합니다. 데이터셋 실행 스크립트가 같은 함수를
    부르므로, 게이트와 스코어가 같은 답을 봅니다.

    **끝에 `observability.flush()`을 부릅니다.** pytest 는 짧게 살다 죽습니다.
    안 부르면 그래프 내부 trace가 버퍼에 남은 채 pytest가 죽어 Langfuse에 안 남습니다.
    """
    once: Once[str, list[TurnRun]] = Once()

    async def run(case: ChatCase) -> list[TurnRun]:
        return await once.run(case.name, lambda: run_deployed(case, chat_settings))

    yield run
    observability.flush()
