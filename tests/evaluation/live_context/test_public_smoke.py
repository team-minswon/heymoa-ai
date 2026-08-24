import json

import pytest

from heymoa.infrastructure.agent.live.classifier import build_live_context_classifier
from heymoa.infrastructure.config.policies import load_prompts
from heymoa.infrastructure.config.settings import LlmSettings
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from tests.evaluation.execution import require_api_key
from tests.evaluation.live_context.judge import JUDGE_SPEC, LiveContextJudge
from tests.evaluation.live_context.matching import match_units
from tests.evaluation.live_context.public_smoke import load_public_smoke_cases
from tests.evaluation.live_context.quality import actual_units

pytestmark = [pytest.mark.eval, pytest.mark.asyncio]


async def test_public_live_context_smoke는_실제_openai로_핵심_다섯_case를_분류합니다() -> None:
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
    reports: dict[str, dict[str, int]] = {}
    judge_cases = []

    for case in load_public_smoke_cases():
        result = await classifier.classify(case.snapshot, run_key=f"smoke_{case.name}")
        emitted = actual_units(result, case.snapshot.candidates)
        report = match_units(
            case.expected_units,
            emitted,
            question_answer_sets=case.question_answer_sets,
            raw_delta_saturated=result.raw_delta_saturated,
            semantic_unit_saturated=result.semantic_unit_saturated,
        )
        if case.require_empty:
            assert not emitted, f"{case.name}: durable 출력이 없어야 합니다: {emitted}"
        else:
            assert report.matched_supported_units == len(case.expected_units), (
                f"{case.name}: 필수 의미 단위를 찾지 못했습니다: {emitted}"
            )
            assert report.unmatched_actual_units == 0, (
                f"{case.name}: 예상하지 않은 의미 단위가 있습니다: {emitted}"
            )
            assert report.false_question_closures == 0, (
                f"{case.name}: 답이 불완전한 Question을 닫았습니다"
            )
        reports[case.name] = {
            "matched": report.matched_supported_units,
            "expected": len(case.expected_units),
            "emitted": len(emitted),
        }
        judge_cases.append((case, emitted))

    judge = LiveContextJudge(models.chat_model(JUDGE_SPEC, max_retries=0))
    judged = await judge.judge(judge_cases)

    print(f"LIVE_CONTEXT_PUBLIC_SMOKE={json.dumps(reports, ensure_ascii=False, sort_keys=True)}")
    print(
        "LIVE_CONTEXT_PUBLIC_JUDGE="
        f"{json.dumps(judged.report(), ensure_ascii=False, sort_keys=True)}"
    )
