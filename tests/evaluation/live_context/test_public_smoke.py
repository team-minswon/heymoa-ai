import json

import pytest

from heymoa.application.dto.live_context import ClassificationResult
from heymoa.infrastructure.agent.live.classifier import build_live_context_classifier
from heymoa.infrastructure.config.policies import load_prompts
from heymoa.infrastructure.config.settings import LlmSettings
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from tests.evaluation.execution import require_api_key
from tests.evaluation.live_context.judge import JUDGE_SPEC, LiveContextJudge
from tests.evaluation.live_context.public_smoke import (
    PublicSmokeCase,
    load_public_smoke_cases,
    run_public_smoke,
)

pytestmark = [pytest.mark.eval, pytest.mark.asyncio]


async def test_public_live_context_smoke는_실제_openai로_공개_진단_dataset을_검증합니다() -> None:
    settings = LlmSettings()
    api_key = settings.api_key.get_secret_value()
    require_api_key(api_key)
    if settings.api_base is not None:
        pytest.fail("실제 OpenAI smoke에서는 LLM_BASE_URL을 비워야 합니다")
    prompts = load_prompts()
    models = ModelRegistry(api_key)
    classifier = build_live_context_classifier(
        models,
        StaticPrompts(prompts),
    )
    judge = LiveContextJudge(models.chat_model(JUDGE_SPEC, max_retries=0))

    async def classify(case: PublicSmokeCase) -> ClassificationResult:
        return await classifier.classify(case.snapshot, run_key=f"smoke_{case.name}")

    batch = await run_public_smoke(load_public_smoke_cases(), classify, judge.judge)
    reports = {item.case.name: item.metric() for item in batch.evaluations}

    print(f"LIVE_CONTEXT_PUBLIC_SMOKE={json.dumps(reports, ensure_ascii=False, sort_keys=True)}")
    if batch.judged is not None:
        print(
            "LIVE_CONTEXT_PUBLIC_JUDGE="
            f"{json.dumps(batch.judged.report(), ensure_ascii=False, sort_keys=True)}"
        )
    if batch.failures:
        pytest.fail("\n".join(batch.failures))
