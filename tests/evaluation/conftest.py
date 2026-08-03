"""실제 모델로 도는 평가. 돈이 들고 결과가 매번 다릅니다.

`LLM_API_KEY`가 없으면 통째로 건너뜁니다. `-m 'not eval'`이 기본이라 명시해야만 돕니다.
"""

from collections.abc import Awaitable, Callable, Iterator

import pytest

from heymoa.domain.entities.analysis import AnalysisResult
from heymoa.domain.entities.transcript import Transcript
from heymoa.infrastructure import observability
from heymoa.infrastructure.agent.analysis.analyzer import LangGraphAnalyzer
from heymoa.infrastructure.config.policies import load_analysis_policy
from heymoa.infrastructure.container import Settings
from tests.evaluation.analysis.loading import CASES
from tests.evaluation.chatbot.harness import TurnRun, build_models, build_prompts, run_case
from tests.evaluation.chatbot.loading import ChatCase

Analyze = Callable[[Transcript], Awaitable[AnalysisResult]]

_CASE_NAMES = {id(case.transcript): case.name for case in CASES}
"""Langfuse에서 `eval-{이름}`으로 지난 실행을 다시 찾기 위한 조회표입니다.

`id(transcript)`는 실행마다 바뀌므로 run_key로 쓰면 안 됩니다 — 케이스가 정한
안정적인 이름으로 바꿔줍니다. 표에 없는 전사(직접 만든 것)는 `eval-unknown`이 됩니다.
"""


@pytest.fixture(scope="session")
def analyzer() -> Iterator[LangGraphAnalyzer]:
    """콜백을 직접 붙입니다. 앱은 lifespan에서 붙이는데 여기는 그 경로를 안 지납니다.

    안 붙이면 `LANGFUSE_ENVIRONMENT=eval`로 돌려도 trace가 하나도 안 생깁니다.
    끝에 `observability.flush()`을 부르는 이유 — pytest는 짧게 살다 죽어서, 배치가
    나가기 전에 프로세스가 끝나면 보낸 적이 없는 것과 같습니다.
    """
    # 환경변수만 보면 `.env`에만 키를 넣은 사람은 이유도 모른 채 건너뛰게 됩니다.
    settings = Settings.from_env()
    if not settings.llm.api_key.get_secret_value():
        pytest.skip("LLM_API_KEY가 없다")
    # 프롬프트 소스를 넘겨야 eval이 Langfuse production 프롬프트를 검증합니다.
    # 키가 없으면 `StaticPrompts`라 yml이 곧 프롬프트인, 지금과 같은 동작입니다.
    yield LangGraphAnalyzer(
        load_analysis_policy(),
        build_models(settings),
        build_prompts(settings),
        observability.build_callback_factory(settings.observability),
    )
    observability.flush()


@pytest.fixture(scope="session")
def analyze(analyzer: LangGraphAnalyzer) -> Analyze:
    """전사 하나당 한 번만 호출합니다. 케이스마다 부르면 비용이 배로 듭니다."""
    cache: dict[int, AnalysisResult] = {}

    async def run(transcript: Transcript) -> AnalysisResult:
        key = id(transcript)
        if key not in cache:
            name = _CASE_NAMES.get(key, "unknown")
            cache[key] = await analyzer.analyze(transcript, run_key=f"eval-{name}")
        return cache[key]

    return run


# ── 챗봇 eval ────────────────────────────────────────────────────────────

RunChat = Callable[[ChatCase], Awaitable[list[TurnRun]]]


@pytest.fixture(scope="session")
def chat_settings() -> Settings:
    settings = Settings.from_env()
    if not settings.llm.api_key.get_secret_value():
        pytest.skip("LLM_API_KEY가 없다")
    return settings


@pytest.fixture(scope="session")
def run_chat(chat_settings: Settings) -> Iterator[RunChat]:
    """케이스 하나를 한 번만 돌리고 결과를 캐시합니다. 다시 부르면 비용이 배로 듭니다.

    답을 만드는 일은 `chatbot/harness.py`가 합니다. 데이터셋 실행 스크립트가 같은 함수를
    부르므로, 게이트와 스코어가 같은 답을 봅니다.

    **끝에 `observability.flush()`을 부릅니다** — analyzer fixture와 같은 이유입니다.
    안 부르면 그래프 내부 trace가 버퍼에 남은 채 pytest가 죽어 Langfuse에 안 남습니다.
    """
    cache: dict[str, list[TurnRun]] = {}

    async def run(case: ChatCase) -> list[TurnRun]:
        if case.name not in cache:
            cache[case.name] = await run_case(case, chat_settings)
        return cache[case.name]

    yield run
    observability.flush()
