"""실제 모델로 도는 평가. 돈이 들고 결과가 매번 다릅니다.

`-m 'not eval'`이 기본이라 명시해야만 돕니다. 명시했는데 `LLM_API_KEY`가 없으면
건너뛰지 않고 실패합니다 — 조용한 초록이 가장 나쁩니다.
"""

import hashlib
from collections.abc import Awaitable, Callable, Iterator

import pytest

from benchmarks.chat.cases import ChatCase
from benchmarks.chat.run import TurnRun
from heymoa.application.dto.live import ClassificationResult
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.infrastructure import observability
from heymoa.infrastructure.agent.live.classifier import build_live_context_classifier
from heymoa.infrastructure.config.settings import LlmSettings
from heymoa.infrastructure.container import Settings
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from heymoa.infrastructure.policies.live import configured_model_version
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.ports import SnapshotShortlistIndex
from tests.evaluation.chatbot.deployed import run_deployed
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
