import json

import pytest

from heymoa.application.dto.live import ClassificationResultDto
from heymoa.infrastructure.agent.live.classifier import build_live_context_classifier
from heymoa.infrastructure.agent.live.model_io.phrases import LivePhrases
from heymoa.infrastructure.config.settings import LlmSettings
from heymoa.infrastructure.llm.prompts.source import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.ports import SnapshotShortlistIndex
from tests.evaluation.execution import require_api_key
from tests.evaluation.live_context.judge import build_live_context_judge
from tests.evaluation.live_context.public_smoke import (
    PublicSmokeCase,
    load_public_smoke_cases,
    run_public_smoke,
)
from tests.evaluation.live_context.public_smoke_observer import PublicSmokeClassifierObserver
from tests.evaluation.live_context.public_smoke_reporting import public_smoke_report

pytestmark = [pytest.mark.eval, pytest.mark.asyncio]


async def test_public_live_context_smoke는_실제_openai로_공개_진단_dataset을_검증합니다() -> None:
    settings = LlmSettings()
    api_key = settings.api_key.get_secret_value()
    require_api_key(api_key)
    policies = load_policies()
    prompts = policies.prompt_fallbacks
    models = ModelRegistry(
        api_key,
        settings.base_url,
        timeout_seconds=policies.gateway.request_timeout_seconds,
        providers=policies.gateway.allowed_providers,
    )
    model_observer = PublicSmokeClassifierObserver()
    # 피드가 없는 자리라 색인을 snapshot 이 대신합니다. 안 두면 신선도 판정이 후보를
    # 전부 빼서, 모델이 CREATE 밖에 못 하는 상태를 재게 됩니다.
    index = SnapshotShortlistIndex()
    classifier = build_live_context_classifier(
        models,
        StaticPrompts(prompts),
        policies.live.context,
        index,
        window_lines=policies.live.max_context_segments,
        phrases=LivePhrases.from_phrases(policies.phrases),
        model_observer=model_observer,
    )
    judge = build_live_context_judge(api_key, settings.base_url)

    async def classify(case: PublicSmokeCase) -> ClassificationResultDto:
        return await classifier.classify(index.mirror(case.snapshot), run_key=f"smoke_{case.name}")

    batch = await run_public_smoke(load_public_smoke_cases(), classify, judge.judge)
    report = public_smoke_report(
        batch,
        classifier_calls=model_observer.report(),
        judge_report=None if batch.judged is None else batch.judged.report(),
    )
    print(f"LIVE_CONTEXT_PUBLIC_EVAL={json.dumps(report, ensure_ascii=False, sort_keys=True)}")
    if report["failures"]:
        pytest.fail("\n".join(report["failures"]))
