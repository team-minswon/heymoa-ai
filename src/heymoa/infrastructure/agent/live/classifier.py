import time
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import replace
from typing import Any
from uuid import UUID

import anyio
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage
from langchain_core.outputs import LLMResult
from langchain_core.runnables import RunnableConfig
from langchain_core.runnables.config import set_config_context
from langchain_core.runnables.utils import coro_with_context

from heymoa.application.dto.live import ClassificationResultDto, LiveSnapshotDto
from heymoa.application.dto.live.snapshot import SnapshotValidationError
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.live.errors import (
    LiveAuthError,
    LiveContractError,
    LiveModelBlockedError,
    LiveModelRetryableError,
)
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.interfaces.proposal_index import ProposalIndexReader
from heymoa.application.policies.classification import (
    ClassificationPolicy,
    LiveContextSpec,
    PrecisionJudgeSpec,
)
from heymoa.application.policies.nodes import Effort, NodeSpec
from heymoa.application.services.live.precision import PrecisionOutcome, select_precision_items
from heymoa.infrastructure.agent.live.graph import build_live_context_graph
from heymoa.infrastructure.agent.live.inputs.vectors import QueryVectors
from heymoa.infrastructure.agent.live.model_io.phrases import LivePhrases
from heymoa.infrastructure.agent.live.precision import ModelPrecisionJudge
from heymoa.infrastructure.agent.live.state import (
    PRECISION,
    RESULT,
    RUN_KEY,
    SNAPSHOT,
    LiveContextState,
)
from heymoa.infrastructure.llm.failures import FailureKind, translate
from heymoa.infrastructure.llm.prompts import PromptSource
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from heymoa.infrastructure.observability.live_classifier import LiveClassifierObserver

__all__ = ["LiveContextClassifier", "build_live_context_classifier"]


class LiveContextClassifier(ContextClassifier):
    def __init__(
        self,
        model: BaseChatModel,
        model_spec: NodeSpec,
        prompts: PromptSource,
        tokenizer: TokenCodec,
        policy: ClassificationPolicy,
        *,
        phrases: LivePhrases,
        index: ProposalIndexReader,
        model_observer: LiveClassifierObserver | None = None,
        monotonic: Callable[[], float] = time.perf_counter,
        vectors: QueryVectors | None = None,
        precision: ModelPrecisionJudge | None = None,
    ) -> None:
        self._model_observer = model_observer or LiveClassifierObserver()
        self._monotonic = monotonic
        self._graph = build_live_context_graph(
            model,
            prompts,
            tokenizer,
            policy,
            model_spec,
            index,
            phrases,
            self._model_callbacks,
            vectors=vectors,
            precision=precision,
        )
        self._precision = precision

    async def classify(self, snapshot: LiveSnapshotDto, *, run_key: str) -> ClassificationResultDto:
        results = [result async for result in self.stream_results(snapshot, run_key=run_key)]
        return results[-1]

    async def stream_results(
        self, snapshot: LiveSnapshotDto, *, run_key: str
    ) -> AsyncIterator[ClassificationResultDto]:
        """추출 결과를 내고, 정밀 판정이 끝나면 판정 결과를 냅니다.

        바깥 취소로 판정이 끊기면 그 사유를 관측에 남기고 취소를 그대로 올립니다. 이미 낸
        추출 결과를 쓸지는 부른 쪽이 정합니다.
        """
        config: RunnableConfig = {}
        started = self._monotonic()
        state: LiveContextState = {}
        try:
            with set_config_context(config) as context:
                steps = self._graph.astream(
                    {SNAPSHOT: snapshot, RUN_KEY: run_key}, config=config, stream_mode="values"
                )
                while (step := await coro_with_context(_next_state(steps), context)) is not None:
                    state = step
                    if RESULT in state:
                        yield state[RESULT]
        except SnapshotValidationError as error:
            raise LiveContractError("snapshot 계약 검증에 실패했습니다") from error
        except Exception as error:
            failure = translate(error)
            if failure.retryable:
                raise LiveModelRetryableError("분류 모델 호출을 다시 시도해야 합니다") from error
            if failure.kind is FailureKind.PERMISSION_DENIED:
                raise LiveAuthError("분류 모델 자격 증명이 거부됐습니다") from error
            if failure.kind is FailureKind.MODERATION_BLOCKED:
                raise LiveModelBlockedError("provider 가 분류 입력을 막았습니다") from error
            # 나머지는 이 cycle 만 실패합니다. **잔액 소진도 lane 을 안 세웁니다** —
            # 거절은 과금되지 않고, 충전하면 다음 주기가 저절로 통과합니다.
            raise
        except anyio.get_cancelled_exc_class():
            if RESULT in state:
                self._observe(run_key, self._mark_cut(state), started)
            raise
        self._observe(run_key, state, started)

    def _mark_cut(self, state: LiveContextState) -> LiveContextState:
        """판정할 명제가 있었는데 판정이 안 끝났으면 끊긴 사유를 붙입니다."""
        result = state[RESULT]
        if (
            PRECISION in state
            or self._precision is None
            or not select_precision_items(result, self._precision.spec)
        ):
            return state
        return state | {PRECISION: PrecisionOutcome(result, skipped="cancelled")}

    def _observe(self, run_key: str, state: LiveContextState, started: float) -> None:
        if PRECISION in state:
            self._model_observer.judged(run_key=run_key, outcome=state[PRECISION])
        self._model_observer.classified(
            run_key=run_key,
            result=state[RESULT],
            elapsed_ms=max(0, round((self._monotonic() - started) * 1000)),
        )

    def _model_callbacks(
        self, run_key: str, call: str, model_version: str
    ) -> list[BaseCallbackHandler]:
        """추출(`context`)과 정밀 판정(`precision`)의 호출 지표를 갈래로 나눠 셉니다."""
        return [
            _LiveModelHandler(
                self._model_observer,
                run_key,
                call,
                model_version,
                self._monotonic,
            )
        ]


class _LiveModelHandler(BaseCallbackHandler):
    def __init__(
        self,
        observer: LiveClassifierObserver,
        run_key: str,
        call: str,
        model_version: str,
        monotonic: Callable[[], float],
    ) -> None:
        self._observer = observer
        self._run_key = run_key
        self._call = call
        self._model_version = model_version
        self._monotonic = monotonic
        self._started: dict[UUID, float] = {}

    def on_chat_model_start(
        self,
        serialized: dict[str, Any],
        messages: list[list[BaseMessage]],
        *,
        run_id: UUID,
        **kwargs: Any,
    ) -> None:
        self._started.setdefault(run_id, self._monotonic())

    def on_llm_start(
        self,
        serialized: dict[str, Any],
        prompts: list[str],
        *,
        run_id: UUID,
        **kwargs: Any,
    ) -> None:
        self._started.setdefault(run_id, self._monotonic())

    def on_llm_end(self, response: LLMResult, *, run_id: UUID, **kwargs: Any) -> None:
        message = _first_message(response)
        usage = getattr(message, "usage_metadata", None)
        self._observer.completed(
            run_key=self._run_key,
            call=self._call,
            model_version=self._model_version,
            model_ms=self._elapsed(run_id),
            usage=usage if isinstance(usage, Mapping) else None,
            provider_request_id=getattr(message, "id", None),
            finish_reason=_finish_reason(message),
        )

    def on_llm_error(self, error: BaseException, *, run_id: UUID, **kwargs: Any) -> None:
        failure = translate(error)
        self._observer.failed(
            run_key=self._run_key,
            call=self._call,
            model_version=self._model_version,
            model_ms=self._elapsed(run_id),
            error=error,
            finish_reason=failure.finish_reason,
            provider=failure.provider,
        )

    def _elapsed(self, run_id: UUID) -> int | None:
        started = self._started.pop(run_id, None)
        if started is None:
            return None
        return max(0, round((self._monotonic() - started) * 1000))


async def _next_state(steps: AsyncIterator[Any]) -> Any:
    """그래프를 한 단계 진행해 그 뒤 상태를 돌려줍니다. 끝났으면 `None` 입니다."""
    return await anext(steps, None)


def _first_message(response: LLMResult) -> BaseMessage | None:
    for generations in response.generations:
        for generation in generations:
            message = getattr(generation, "message", None)
            if isinstance(message, BaseMessage):
                return message
    return None


def _finish_reason(message: BaseMessage | None) -> str | None:
    """끝난 이유입니다. 끊겼으면 그 이유(`incomplete_details.reason`), 아니면 응답 상태입니다."""
    metadata = getattr(message, "response_metadata", None) or {}
    details = metadata.get("incomplete_details")
    reason = details.get("reason") if isinstance(details, Mapping) else None
    found = reason or metadata.get("status")
    return found if isinstance(found, str) else None


def build_live_context_classifier(
    models: ModelRegistry,
    prompts: PromptSource,
    deployed: LiveContextSpec,
    index: ProposalIndexReader,
    tokenizer: TokenCodec | None = None,
    *,
    phrases: LivePhrases,
    window_lines: int,
    model_observer: LiveClassifierObserver | None = None,
    vectors: QueryVectors | None = None,
    effort: Effort | None = None,
    shortlist_items: int | None = None,
    window_tokens: int | None = None,
    retrieval: Mapping[str, Any] | None = None,
    precision: PrecisionJudgeSpec | None = None,
) -> ContextClassifier:
    """배포가 정한 모델·토크나이저·정책을 한 자리에서 조립합니다.

    Args:
        window_lines: 앞 맥락 줄 번호의 상한. `LiveContextPolicy.max_context_segments` 를
            그대로 넘깁니다 — 서버에 청하는 개수와 문법의 enum 이 한 값이어야 모델이 본
            줄을 전부 가리킬 수 있습니다.

    `effort`·`shortlist_items`·`window_tokens` 는 계측용 override 입니다. 안 주면
    배포값을 씁니다.

    `vectors` 를 주면 검색이 의미 축까지 세 축으로 돕니다. 안 주면 표면형·식별자 두
    축입니다 — 임베딩이 없거나 실패해도 cycle 이 죽지 않습니다.

    **`QueryVectors` 를 여기서 만들지 않습니다.** 부르는 쪽이 만들어 참조를 쥐고 있어야
    소요 표본(`query_ms`)을 읽을 수 있습니다.

    `precision` 의 정밀 판정이 켜져 있고 판정자가 `model` 이면 추출 뒤에 판정 노드를 붙입니다.
    """
    # `effort` override 는 **재보기 위한 것**입니다. 같은 표본을 다른 강도로 돌려야
    # 강도가 행동을 바꾸는지 갈립니다. 얹은 뒤에 다시 검증합니다 — 갈아 끼우는 자리가
    # 검증을 건너뛰면 그 값은 아무도 안 봅니다.
    spec = (
        deployed
        if effort is None
        else LiveContextSpec.model_validate(deployed.model_dump() | {"effort": effort})
    )
    policy = ClassificationPolicy(
        prompt=spec.prompt,
        max_window_lines=window_lines,
    )
    if window_tokens is not None:
        # WINDOW 는 제값을 내는 입력의 대부분입니다 — 실측에서 가변분 1,152 중 721 이고
        # 판단 대상인 BATCH(52)의 14배입니다. H-2 는 "직전 발화" 가 값을 한다고 했지
        # 300 tok 짜리 창이 값을 한다고 하지 않았습니다. 팔로 갈라 잽니다.
        policy = replace(policy, max_window_tokens=window_tokens)
    if retrieval:
        # 선별 값입니다. 배포는 `live.yml` 의 `retrieval` 을, 재생은 거기에 조건을 얹어 줍니다.
        policy = replace(policy, **retrieval)
    if shortlist_items is not None:
        # 슬롯 수는 정책 상수라 스키마 enum 상한도 함께 움직입니다 — 스키마는 여전히
        # cycle 마다 같습니다. 계측용 override 이고 배포값은 12 입니다.
        policy = replace(policy, max_shortlist_items=shortlist_items)
    return LiveContextClassifier(
        models.chat_model(spec, max_retries=0, output_token_limit=spec.output_token_limit),
        spec,
        prompts,
        tokenizer or TiktokenCodec(),
        policy,
        phrases=phrases,
        index=index,
        model_observer=model_observer,
        vectors=vectors,
        precision=_precision_judge(models, prompts, precision, phrases),
    )


def _precision_judge(
    models: ModelRegistry,
    prompts: PromptSource,
    spec: PrecisionJudgeSpec | None,
    phrases: LivePhrases,
) -> ModelPrecisionJudge | None:
    if spec is None or not spec.has_model_judge():
        return None
    model = models.chat_model(spec, max_retries=0, output_token_limit=spec.output_token_limit)
    return ModelPrecisionJudge(model, spec, prompts, phrases)
