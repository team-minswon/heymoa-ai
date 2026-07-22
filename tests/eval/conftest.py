"""실제 모델로 도는 평가. 돈이 들고 결과가 매번 다릅니다.

`OPENAI_API_KEY`가 없으면 통째로 건너뜁니다. `-m 'not eval'`이 기본이라 명시해야만 돕니다.
"""

from collections.abc import Awaitable, Callable, Iterator

import pytest

from heymoa_ai.domain.entities.analysis import AnalysisResult, Transcript
from heymoa_ai.infrastructure.analysis.graph import LangGraphAnalyzer
from heymoa_ai.infrastructure.config import Settings
from heymoa_ai.infrastructure.llm import build_chat_model
from heymoa_ai.infrastructure.tracing import build_tracing_callbacks, flush_tracing

from .cases import CASES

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
    끝에 `flush_tracing()`을 부르는 이유 — pytest는 짧게 살다 죽어서, 배치가
    나가기 전에 프로세스가 끝나면 보낸 적이 없는 것과 같습니다.
    """
    # 환경변수만 보면 `.env`에만 키를 넣은 사람은 이유도 모른 채 건너뛰게 됩니다.
    settings = Settings()
    if not settings.openai_api_key.get_secret_value():
        pytest.skip("OPENAI_API_KEY가 없다")
    yield LangGraphAnalyzer(build_chat_model(settings), build_tracing_callbacks(settings))
    flush_tracing()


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
