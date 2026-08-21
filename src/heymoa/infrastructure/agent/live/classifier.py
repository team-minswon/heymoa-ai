from typing import cast

from langchain_core.language_models import BaseChatModel

from heymoa.application.dto.live_context import ClassificationResult, ClassificationSnapshot
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.infrastructure.agent.live.graph import build_live_context_graph
from heymoa.infrastructure.agent.live.state import RESULT, RUN_KEY, SNAPSHOT
from heymoa.infrastructure.llm.prompts import PromptSource

__all__ = ["LiveContextClassifier"]


class LiveContextClassifier(ContextClassifier):
    def __init__(
        self,
        model: BaseChatModel,
        prompts: PromptSource,
        tokenizer: TokenCodec,
        policy: ClassificationPolicy,
        *,
        model_version: str,
        prompt_version: str,
    ) -> None:
        self._graph = build_live_context_graph(
            model,
            prompts,
            tokenizer,
            policy,
            model_version=model_version,
            prompt_version=prompt_version,
        )

    async def classify(
        self, snapshot: ClassificationSnapshot, *, run_key: Tsid
    ) -> ClassificationResult:
        state = await self._graph.ainvoke({SNAPSHOT: snapshot, RUN_KEY: run_key})
        return cast(ClassificationResult, state[RESULT])
