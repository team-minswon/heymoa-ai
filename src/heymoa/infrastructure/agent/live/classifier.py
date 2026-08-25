from langchain_core.language_models import BaseChatModel

from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.application.policies.nodes import NodeSpec
from heymoa.application.services.live.classification import LiveContextClassificationService
from heymoa.infrastructure.agent.live.model import LangChainLiveContextModel
from heymoa.infrastructure.config.live_context import LIVE_CONTEXT_NODE
from heymoa.infrastructure.llm.prompts import PromptSource
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec

__all__ = ["build_live_context_classifier", "live_context_classifier"]


def live_context_classifier(
    model: BaseChatModel,
    prompts: PromptSource,
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
    model_spec: NodeSpec,
) -> ContextClassifier:
    return LiveContextClassificationService(
        LangChainLiveContextModel(model, prompts, tokenizer, policy, model_spec),
        tokenizer,
        policy,
    )


def build_live_context_classifier(
    models: ModelRegistry,
    prompts: PromptSource,
) -> ContextClassifier:
    """배포에 고정한 모델·토크나이저·정책을 한 자리에서 조립합니다."""
    policy = ClassificationPolicy(prompt=LIVE_CONTEXT_NODE.prompt)
    tokenizer = TiktokenCodec()
    return live_context_classifier(
        models.chat_model(LIVE_CONTEXT_NODE),
        prompts,
        tokenizer,
        policy,
        LIVE_CONTEXT_NODE,
    )
