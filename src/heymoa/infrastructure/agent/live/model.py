from collections import Counter
from collections.abc import Mapping
from typing import Any

from langchain_core.exceptions import OutputParserException
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from pydantic import TypeAdapter, ValidationError

from heymoa.application.dto.live_context import (
    CandidateHead,
    ClassificationSnapshot,
    JsonValue,
    RenderedLine,
)
from heymoa.application.interfaces.live.model import (
    DeltaOutcome,
    LiveContextModel,
    ModelClassification,
)
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.application.policies.nodes import NodeSpec
from heymoa.application.services.live.context import RenderedContext
from heymoa.application.services.live.shortlist import ShortlistResult
from heymoa.domain.value_objects.live_context import DropReason
from heymoa.infrastructure.agent.live.render import render_model_input
from heymoa.infrastructure.agent.live.schema import EvidenceRoleError, ModelDelta, RawModelOutput
from heymoa.infrastructure.agent.live.transformation import resolve_delta
from heymoa.infrastructure.agent.live.validation import InvalidDeltaError
from heymoa.infrastructure.config.live_context import configured_model_version
from heymoa.infrastructure.llm.prompts import (
    PromptSource,
    call_linked,
    grounding,
    instructions,
)

__all__ = ["LangChainLiveContextModel", "resolve_outcomes"]

_MODEL_DELTA: TypeAdapter[ModelDelta] = TypeAdapter(ModelDelta)


class LangChainLiveContextModel(LiveContextModel):
    """LangChain 구조화 출력으로 delta를 받아 ID로 해소합니다."""

    def __init__(
        self,
        model: BaseChatModel,
        prompts: PromptSource,
        tokenizer: TokenCodec,
        policy: ClassificationPolicy,
        model_spec: NodeSpec,
    ) -> None:
        if model_spec.prompt != policy.prompt:
            raise ValueError("model spec과 policy의 prompt가 다릅니다")
        self._model = model
        self._prompts = prompts
        self._tokenizer = tokenizer
        self._policy = policy
        self._model_version = configured_model_version(model_spec)

    async def classify(
        self,
        snapshot: ClassificationSnapshot,
        context: RenderedContext,
        shortlist: ShortlistResult,
        *,
        run_key: str,
    ) -> ModelClassification:
        prompt = await self._prompts.resolve(self._policy.prompt)
        response = await call_linked(
            self._model.with_structured_output(
                RawModelOutput,
                method="function_calling",
                strict=False,
                include_raw=True,
            ),
            prompt,
            instructions(SystemMessage(prompt.text)),
            grounding(),
            [HumanMessage(render_model_input(context, shortlist))],
            _trace(prompt.version, run_key),
        )
        return ModelClassification(
            outcomes=resolve_outcomes(
                _parsed(response), snapshot, context, shortlist, self._tokenizer, self._policy
            ),
            model_version=self._model_version,
            prompt_version=prompt.version,
        )


def resolve_outcomes(
    output: RawModelOutput,
    snapshot: ClassificationSnapshot,
    context: RenderedContext,
    shortlist: ShortlistResult,
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> tuple[DeltaOutcome, ...]:
    """추려서 보여준 후보와 렌더한 줄만 가리킬 수 있습니다."""
    visible = {head.ordinal for head in shortlist.heads}
    heads = {head.ordinal: head for head in snapshot.candidates if head.ordinal in visible}
    lines = {line.line: line for line in context.line_map}
    parsed = tuple(_parse(index, raw) for index, raw in enumerate(output.deltas))
    duplicated = _duplicated_targets(parsed)
    return tuple(_outcome(item, duplicated, heads, lines, tokenizer, policy) for item in parsed)


def _outcome(
    item: "_Parsed",
    duplicated: frozenset[int],
    heads: dict[int, CandidateHead],
    lines: Mapping[int, RenderedLine],
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> DeltaOutcome:
    if item.drop_reason is not None:
        return _dropped(item, item.drop_reason)
    model = item.model
    if model is None:
        raise RuntimeError("읽지도 버리지도 못한 delta가 있습니다")
    if getattr(model, "target_ordinal", None) in duplicated:
        return _dropped(item, DropReason.DUPLICATE_TARGET)
    try:
        delta, units = resolve_delta(item.output_ordinal, model, heads, lines, tokenizer, policy)
    except InvalidDeltaError as error:
        return _dropped(item, error.reason)
    return DeltaOutcome(item.output_ordinal, item.raw, delta, None, units)


class _Parsed:
    __slots__ = ("drop_reason", "model", "output_ordinal", "raw")

    def __init__(
        self,
        output_ordinal: int,
        raw: JsonValue,
        model: ModelDelta | None,
        drop_reason: DropReason | None = None,
    ) -> None:
        self.output_ordinal = output_ordinal
        self.raw = raw
        self.model = model
        self.drop_reason = drop_reason


def _dropped(item: _Parsed, reason: DropReason) -> DeltaOutcome:
    return DeltaOutcome(item.output_ordinal, item.raw, None, reason, 0)


def _duplicated_targets(parsed: tuple[_Parsed, ...]) -> frozenset[int]:
    """같은 후보를 두 번 고치면 어느 쪽이 맞는지 고를 근거가 없어 둘 다 버립니다."""
    counts = Counter(
        item.model.target_ordinal
        for item in parsed
        if item.model is not None and hasattr(item.model, "target_ordinal")
    )
    return frozenset(target for target, count in counts.items() if count > 1)


def _parse(output_ordinal: int, raw: JsonValue) -> _Parsed:
    try:
        return _Parsed(output_ordinal, raw, _MODEL_DELTA.validate_python(raw))
    except ValidationError as error:
        return _Parsed(output_ordinal, raw, None, _parse_drop_reason(error))


def _parse_drop_reason(error: ValidationError) -> DropReason:
    for detail in error.errors():
        context = detail.get("ctx")
        if isinstance(context, dict) and isinstance(context.get("error"), EvidenceRoleError):
            return DropReason.INVALID_EVIDENCE_ROLE
    return DropReason.SCHEMA_INVALID


def _parsed(response: Any) -> RawModelOutput:
    parsed = response.get("parsed") if isinstance(response, dict) else None
    if isinstance(parsed, RawModelOutput):
        return parsed
    error = response.get("parsing_error") if isinstance(response, dict) else None
    if isinstance(error, Exception):
        raise error
    raise OutputParserException(f"구조화 출력을 읽지 못했습니다: {type(parsed).__name__}")


def _trace(prompt_version: str, run_key: str) -> RunnableConfig:
    return {
        "run_name": "classify-live-context",
        "metadata": {
            "feature": "live_context_classifier",
            "prompt_version": prompt_version,
            "run_key": run_key,
        },
        "tags": ["live-context-classifier"],
    }
