"""배포와 같은 조립으로 채팅 케이스를 돌립니다.

pytest 게이트(`tests/evaluation/conftest.py`)와 데이터셋 실행 스크립트
(`scripts/run_chatbot_eval.py`)가 이 함수로 답을 만듭니다. 실험은 이 길을 안 쓰고 카세트를 문
모델로 `benchmarks.chat.run` 을 직접 부릅니다.
"""

from benchmarks.chat.cases import ChatCase
from benchmarks.chat.run import TurnRun, run_case
from benchmarks.settings import DEFAULT_SETTINGS, load_settings
from heymoa.infrastructure import observability
from heymoa.infrastructure.container import Settings
from heymoa.infrastructure.llm.prompts import LangfusePrompts, PromptSource, StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import load_policies

__all__ = ["build_models", "build_prompts", "run_deployed"]


def build_models(settings: Settings) -> ModelRegistry:
    gateway = load_policies().gateway
    return ModelRegistry(
        settings.llm.api_key.get_secret_value(),
        settings.llm.base_url,
        timeout_seconds=gateway.request_timeout_seconds,
        providers=gateway.allowed_providers,
    )


def build_prompts(settings: Settings) -> PromptSource:
    """**Langfuse를 켜면 평가가 production 프롬프트를 검증합니다.**"""
    policies = load_policies()
    fallbacks = policies.prompt_fallbacks
    if settings.observability.tracing_enabled:
        return LangfusePrompts(fallbacks, policies.prompt_fetch)
    return StaticPrompts(fallbacks)


async def run_deployed(case: ChatCase, settings: Settings) -> list[TurnRun]:
    """케이스 하나를 **운영 채팅과 같은 설정으로** 돌립니다 (APP-236).

    모델과 추론 강도는 `profiles.yml`이 정하므로, 정책을 그대로 읽는 것이 곧 운영과 같게 재는 것입니다.
    """
    return await run_case(
        case,
        policies=load_policies(),
        models=build_models(settings),
        prompts=build_prompts(settings),
        callbacks=observability.build_callback_factory(settings.observability),
        settings=load_settings(DEFAULT_SETTINGS).chat,
    )
