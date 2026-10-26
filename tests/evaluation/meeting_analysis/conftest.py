"""회의 분석 smoke 가 같이 쓰는 실제 게이트웨이 생성기입니다. 키가 없으면 건너뛰지 않고 실패합니다."""

import pytest

from heymoa.infrastructure.agent.analysis.meeting import LangChainMeetingGenerator
from heymoa.infrastructure.config.settings import LlmSettings
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.rendering.meeting_summary import SummaryPhrases
from tests.evaluation.execution import require_api_key


@pytest.fixture(scope="session")
def meeting_generator() -> LangChainMeetingGenerator:
    settings = LlmSettings()
    api_key = settings.api_key.get_secret_value()
    require_api_key(api_key)
    policies = load_policies()
    models = ModelRegistry(
        api_key,
        settings.base_url,
        timeout_seconds=policies.gateway.request_timeout_seconds,
        providers=policies.gateway.allowed_providers,
    )
    return LangChainMeetingGenerator(
        policies.meeting_analysis,
        models,
        StaticPrompts(policies.prompt_fallbacks),
        summary=SummaryPhrases.from_phrases(policies.phrases, policies.language),
    )
