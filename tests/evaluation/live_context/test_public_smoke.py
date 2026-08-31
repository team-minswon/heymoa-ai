import json

import pytest

from heymoa.application.dto.live_context import ClassificationResult
from heymoa.infrastructure.agent.live.classifier import build_live_context_classifier
from heymoa.infrastructure.config.settings import LlmSettings
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import load_policies
from tests.evaluation.execution import require_api_key
from tests.evaluation.live_context.judge import JUDGE_SPEC, LiveContextJudge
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
    )
    model_observer = PublicSmokeClassifierObserver()
    classifier = build_live_context_classifier(
        models,
        StaticPrompts(prompts),
        policies.live.context,
        model_observer=model_observer,
    )
    judge = LiveContextJudge(models.chat_model(JUDGE_SPEC, max_retries=0))

    async def classify(case: PublicSmokeCase) -> ClassificationResult:
        return await classifier.classify(case.snapshot, run_key=f"smoke_{case.name}")

    batch = await run_public_smoke(load_public_smoke_cases(), classify, judge.judge)
    report = public_smoke_report(
        batch,
        classifier_calls=model_observer.report(),
        judge_report=None if batch.judged is None else batch.judged.report(),
    )
    print(f"LIVE_CONTEXT_PUBLIC_EVAL={json.dumps(report, ensure_ascii=False, sort_keys=True)}")
    if report["failures"]:
        pytest.fail("\n".join(report["failures"]))
