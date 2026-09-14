"""실제 모델로 도는 평가. 돈이 들고 결과가 매번 다릅니다.

`-m 'not eval'`이 기본이라 명시해야만 돕니다. 명시했는데 `LLM_API_KEY`가 없으면
건너뛰지 않고 실패합니다 — 조용한 초록이 가장 나쁩니다.
"""

import hashlib
from collections.abc import Awaitable, Callable, Iterator

import pytest

from benchmarks.chat.case import ChatCase
from benchmarks.chat.run import TurnRun
from heymoa.application.dto.live import ClassificationResult
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.domain.entities.analysis import AnalysisResult
from heymoa.domain.entities.transcript import Transcript
from heymoa.infrastructure import observability
from heymoa.infrastructure.agent.analysis.analyzer import LangGraphAnalyzer
from heymoa.infrastructure.agent.live.classifier import build_live_context_classifier
from heymoa.infrastructure.config.settings import LlmSettings
from heymoa.infrastructure.container import Settings
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from heymoa.infrastructure.policies.live import configured_model_version
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.ports import SnapshotShortlistIndex
from tests.evaluation.analysis.loading import CASES
from tests.evaluation.chatbot.deployed import build_models, build_prompts, run_deployed
from tests.evaluation.execution import Once, require_api_key
from tests.evaluation.live_context.cases import (
    AnnotatedCase,
    AnnotatedCaseSet,
    EvaluationPins,
    eval_run_key,
    load_annotated_cases,
)
from tests.evaluation.live_context.loading import load_private_eval_dataset
from tests.evaluation.live_context.quality import validate_result_pins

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
    # 환경변수만 보면 `.env`에만 키를 넣은 사람은 이유도 모른 채 멈추게 됩니다.
    settings = Settings.from_env()
    require_api_key(settings.llm.api_key.get_secret_value())
    # 프롬프트 소스를 넘겨야 eval이 Langfuse production 프롬프트를 검증합니다.
    # 키가 없으면 `StaticPrompts`라 yml이 곧 프롬프트인, 지금과 같은 동작입니다.
    yield LangGraphAnalyzer(
        load_policies().analysis,
        build_models(settings),
        build_prompts(settings),
        observability.build_callback_factory(settings.observability),
    )
    observability.flush()


@pytest.fixture(scope="session")
def analyze(analyzer: LangGraphAnalyzer) -> Analyze:
    """전사 하나당 한 번만 호출합니다. 케이스마다 부르면 비용이 배로 듭니다."""
    once: Once[int, AnalysisResult] = Once()

    async def run(transcript: Transcript) -> AnalysisResult:
        key = id(transcript)
        name = _CASE_NAMES.get(key, "unknown")
        return await once.run(key, lambda: analyzer.analyze(transcript, run_key=f"eval-{name}"))

    return run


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

    **끝에 `observability.flush()`을 부릅니다** — analyzer fixture와 같은 이유입니다.
    안 부르면 그래프 내부 trace가 버퍼에 남은 채 pytest가 죽어 Langfuse에 안 남습니다.
    """
    once: Once[str, list[TurnRun]] = Once()

    async def run(case: ChatCase) -> list[TurnRun]:
        return await once.run(case.name, lambda: run_deployed(case, chat_settings))

    yield run
    observability.flush()


RunLiveContext = Callable[[AnnotatedCase], Awaitable[ClassificationResult]]


@pytest.fixture(scope="session")
def live_context_case_set() -> AnnotatedCaseSet:
    """승인 artifact가 없거나 private runtime이 아니면 skip하지 않고 실패합니다."""
    return load_annotated_cases(load_private_eval_dataset())


@pytest.fixture(scope="session")
def live_context_index() -> SnapshotShortlistIndex:
    """피드가 없는 자리라 색인을 snapshot 이 대신합니다.

    안 두면 신선도 판정이 후보를 전부 빼서, 모델이 CREATE 밖에 못 하는 상태를 재게 됩니다.
    """
    return SnapshotShortlistIndex()


@pytest.fixture(scope="session")
def live_context_classifier(
    live_context_case_set: AnnotatedCaseSet, live_context_index: SnapshotShortlistIndex
) -> ContextClassifier:
    settings = LlmSettings()
    api_key = settings.api_key.get_secret_value()
    require_api_key(api_key)
    policies = load_policies()
    deployed = policies.live.context
    policy = ClassificationPolicy()
    prompts = policies.prompt_fallbacks
    tokenizer = TiktokenCodec()
    prompt_sha = hashlib.sha256(prompts[policy.prompt].encode()).hexdigest()
    pins = EvaluationPins(
        model_version=configured_model_version(deployed),
        prompt_version=f"sha256:{prompt_sha}",
        tokenizer_version=tokenizer.version,
        shortlist_version=policy.shortlist_version,
    )
    if pins != live_context_case_set.pins:
        pytest.fail(
            "private artifact의 model/prompt/tokenizer/shortlist pin이 현재 코드와 다릅니다"
        )
    if deployed.prompt != policy.prompt:
        pytest.fail("live.yml과 ClassificationPolicy의 prompt가 다릅니다")
    return build_live_context_classifier(
        ModelRegistry(
            api_key,
            settings.base_url,
            timeout_seconds=policies.gateway.request_timeout_seconds,
            providers=policies.gateway.allowed_providers,
        ),
        StaticPrompts(prompts),
        deployed,
        live_context_index,
        window_lines=policies.live.max_context_segments,
    )


@pytest.fixture(scope="session")
def run_live_context(
    live_context_classifier: ContextClassifier,
    live_context_case_set: AnnotatedCaseSet,
    live_context_index: SnapshotShortlistIndex,
) -> RunLiveContext:
    once: Once[str, ClassificationResult] = Once()

    async def run(case: AnnotatedCase) -> ClassificationResult:
        async def classify() -> ClassificationResult:
            result = await live_context_classifier.classify(
                live_context_index.mirror(case.snapshot),
                run_key=eval_run_key(case.case_id),
            )
            validate_result_pins(result, live_context_case_set.pins)
            return result

        return await once.run(case.case_id, classify)

    return run
