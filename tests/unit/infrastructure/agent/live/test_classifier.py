import asyncio
import hashlib
from collections.abc import Callable
from typing import Any, cast
from uuid import UUID

import pytest
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult
from langchain_core.runnables import RunnableLambda

from heymoa.application.dto.live_context import (
    CandidateHead,
    ClassificationSnapshot,
    TranscriptSegment,
)
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.application.policies.nodes import Effort, NodeSpec
from heymoa.domain.value_objects.live_context import (
    CandidateKind,
    CandidateStatus,
    Operation,
    SelectionChannel,
)
from heymoa.infrastructure.agent.live import classifier as classifier_module
from heymoa.infrastructure.agent.live.classifier import (
    LiveContextClassifier,
    build_live_context_classifier,
)
from heymoa.infrastructure.agent.live.schema import RawModelOutput
from heymoa.infrastructure.config.live_context import LIVE_CONTEXT_NODE
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.observability.live_classifier import LiveClassifierObserver


class WordCodec(TokenCodec):
    @property
    def version(self) -> str:
        return "test:word"

    def size_of(self, text: str) -> int:
        return len(text.split())

    def longest_suffix(self, text: str, limit: int) -> tuple[str, int]:
        words = text.split()
        if limit <= 0:
            return "", len(text)
        suffix = " ".join(words[-limit:])
        return suffix, text.rfind(suffix)


class CapturingModel:
    def __init__(self, reply: RawModelOutput | None = None, error: Exception | None = None) -> None:
        self.reply = reply if reply is not None else RawModelOutput(deltas=[])
        self.error = error
        self.calls = 0
        self.configs: list[object] = []
        self.messages: list[str] = []
        self.structured_options: list[dict[str, object]] = []
        self.structured_schema: object | None = None

    def with_structured_output(self, schema: object, **kwargs: object) -> "CapturingModel":
        self.structured_schema = schema
        self.structured_options.append(kwargs)
        return self

    async def ainvoke(self, messages: object, config: object = None) -> dict[str, object]:
        self.calls += 1
        self.configs.append(config)
        self.messages.append(_messages_text(messages))
        return {
            "raw": object(),
            "parsed": None if self.error else self.reply,
            "parsing_error": self.error,
        }


class BlockingModel(CapturingModel):
    def __init__(self) -> None:
        super().__init__()
        self.started = asyncio.Event()
        self.finished = asyncio.Event()

    async def ainvoke(self, messages: object, config: object = None) -> dict[str, object]:
        self.started.set()
        try:
            await asyncio.Event().wait()
        finally:
            self.finished.set()
        raise AssertionError("취소 뒤에는 도달하지 않아야 합니다")


def _messages_text(messages: object) -> str:
    if not isinstance(messages, list):
        return str(messages)
    return "\n".join(str(getattr(message, "content", message)) for message in messages)


def _segment(sequence: int, text: str) -> TranscriptSegment:
    ids = ("0HZX2K7M9Q4AH", "0K9GVJT2C4Q1Z")
    return TranscriptSegment(parse_tsid(ids[sequence - 1]), sequence, text)


def _candidate(**overrides: Any) -> CandidateHead:
    values: dict[str, Any] = {
        "candidate_id": parse_tsid("0K9GVJT2C4Q2B"),
        "ordinal": 1,
        "revision": 3,
        "kind": CandidateKind.DECISION,
        "status": CandidateStatus.OPEN,
        "close_reason": None,
        "content": "목요일에 배포한다",
        "created_sequence": 1,
        "last_evidence_sequence": 1,
        "ai_semantic_revision_count": 1,
    }
    values.update(overrides)
    return CandidateHead(**values)


def _snapshot() -> ClassificationSnapshot:
    return ClassificationSnapshot(
        snapshot_key="a" * 64,
        note_id=parse_tsid("0K9GVJT2C4Q2A"),
        meeting_ended=False,
        max_sequence=1,
        boundary_sequence=None,
        from_sequence=1,
        to_sequence=1,
        batch=(_segment(1, "금요일에 배포한다"),),
        before_sequence=(),
        candidates=(_candidate(),),
    )


def _classifier(
    model: CapturingModel,
    callbacks: Callable[[], list[Any]] = list,
    model_observer: LiveClassifierObserver | None = None,
) -> LiveContextClassifier:
    return LiveContextClassifier(
        cast(BaseChatModel, model),
        StaticPrompts({"live/context-classifier": "system prompt"}),
        WordCodec(),
        ClassificationPolicy(max_window_tokens=300),
        NodeSpec(model="model-v1", effort=Effort.LOW, prompt="live/context-classifier"),
        callbacks,
        model_observer=model_observer,
    )


class RecordingHandler(BaseCallbackHandler):
    def __init__(self) -> None:
        self.chain_names: list[str] = []

    def on_chain_start(
        self,
        serialized: dict[str, Any],
        inputs: dict[str, Any],
        **kwargs: Any,
    ) -> None:
        self.chain_names.append(str(kwargs.get("name")))


class RecordingModelObserver:
    def __init__(self) -> None:
        self.completed_calls: list[dict[str, object]] = []

    def completed(self, **values: object) -> None:
        self.completed_calls.append(values)

    def failed(self, **values: object) -> None:
        raise AssertionError(values)


class Monotonic:
    def __init__(self, *values: float) -> None:
        self._values = iter(values)

    def __call__(self) -> float:
        return next(self._values)


def _valid_create() -> dict[str, object]:
    return {
        "operation": "CREATE",
        "resultKind": "DECISION",
        "content": "금요일에 배포한다",
        "evidence": [{"role": "SUPPORTS", "line": 1}],
        "contextAnchors": [],
    }


@pytest.mark.asyncio
async def test_model에는_id를_숨기고_ordinal과_line만_보낸다() -> None:
    model = CapturingModel(reply=RawModelOutput(deltas=[_valid_create()]))

    result = await _classifier(model).classify(_snapshot(), run_key="0K9GVJT2C4Q2A")

    sent = model.messages[0]
    assert "0K9GVJT2C4Q2B" not in sent
    assert "0HZX2K7M9Q4AH" not in sent
    assert '"ordinal":1' in sent
    assert '"line":1' in sent
    assert model.calls == 1
    assert result.deltas[0].operation is Operation.CREATE
    assert not hasattr(result.deltas[0], "target_candidate_id")


@pytest.mark.asyncio
async def test_with_structured_output_옵션을_고정한다() -> None:
    model = CapturingModel(reply=RawModelOutput(deltas=[]))

    await _classifier(model).classify(_snapshot(), run_key="0K9GVJT2C4Q2A")

    assert model.structured_schema is RawModelOutput
    assert model.structured_options == [
        {"method": "function_calling", "strict": False, "include_raw": True}
    ]
    assert model.calls == 1


@pytest.mark.asyncio
async def test_run_key는_tsid로_해석하지_않고_원문을_trace에_보존한다() -> None:
    model = CapturingModel(reply=RawModelOutput(deltas=[]))

    await _classifier(model).classify(_snapshot(), run_key="attempt_retry-1")

    config = cast(dict[str, Any], model.configs[0])
    assert config["metadata"]["run_key"] == "attempt_retry-1"


@pytest.mark.asyncio
async def test_model_callback은_기존_classifier_callback과_함께_전달한다() -> None:
    own = RecordingHandler()
    model = CapturingModel(reply=RawModelOutput(deltas=[]))

    await _classifier(model, lambda: [own]).classify(_snapshot(), run_key="attempt_1")

    config = cast(dict[str, Any], model.configs[0])
    manager = config["callbacks"]
    handlers = cast(Any, manager).handlers
    assert own in handlers
    assert any(isinstance(handler, classifier_module._LiveModelHandler) for handler in handlers)


@pytest.mark.asyncio
async def test_classifier_callback은_부모_trace를_상속하지_않고_자기_graph만_기록한다() -> None:
    parent = RecordingHandler()
    own = RecordingHandler()
    classifier = _classifier(CapturingModel(), lambda: [own])

    async def invoke(_: str) -> None:
        await classifier.classify(_snapshot(), run_key="attempt_1")

    await RunnableLambda(invoke).ainvoke(
        "start",
        config={"run_name": "outer", "callbacks": [parent]},
    )

    assert parent.chain_names == ["outer"]
    assert own.chain_names.count("LangGraph") == 1
    assert own.chain_names.count("build-context") == 1
    assert own.chain_names.count("invoke-model") == 1


@pytest.mark.asyncio
async def test_classifier_callback_factory는_호출마다_새로_평가한다() -> None:
    handlers: list[RecordingHandler] = []

    def callbacks() -> list[Any]:
        handler = RecordingHandler()
        handlers.append(handler)
        return [handler]

    classifier = _classifier(CapturingModel(), callbacks)

    await classifier.classify(_snapshot(), run_key="attempt_1")
    await classifier.classify(_snapshot(), run_key="attempt_2")

    assert len(handlers) == 2
    assert all(handler.chain_names.count("LangGraph") == 1 for handler in handlers)


@pytest.mark.asyncio
async def test_model_handler는_run_key와_raw_usage를_observer에_전달한다() -> None:
    observer = RecordingModelObserver()
    handler = classifier_module._LiveModelHandler(
        cast(LiveClassifierObserver, observer),
        "attempt_retry-1",
        "model-v1/low",
        Monotonic(1.0, 2.25),
    )
    run_id = UUID("00000000-0000-0000-0000-000000000001")
    response = LLMResult(
        generations=[
            [
                ChatGeneration(
                    message=AIMessage(
                        content="",
                        id="resp_1",
                        usage_metadata={
                            "input_tokens": 100,
                            "output_tokens": 30,
                            "total_tokens": 130,
                        },
                    )
                )
            ]
        ]
    )

    handler.on_chat_model_start({}, [[]], run_id=run_id)
    handler.on_llm_end(response, run_id=run_id)

    assert observer.completed_calls == [
        {
            "run_key": "attempt_retry-1",
            "model_version": "model-v1/low",
            "model_ms": 1250,
            "usage": {
                "input_tokens": 100,
                "output_tokens": 30,
                "total_tokens": 130,
            },
            "provider_request_id": "resp_1",
        }
    ]


@pytest.mark.asyncio
async def test_classifier_취소는_격리된_graph_task까지_취소한다() -> None:
    model = BlockingModel()
    task = asyncio.create_task(_classifier(model).classify(_snapshot(), run_key="attempt_1"))
    await model.started.wait()

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
    assert model.finished.is_set()


@pytest.mark.asyncio
async def test_top_level_parse_failure는_그대로_전파한다() -> None:
    error = ValueError("top-level parse failed")
    model = CapturingModel(error=error)

    with pytest.raises(ValueError, match="top-level parse failed"):
        await _classifier(model).classify(_snapshot(), run_key="0K9GVJT2C4Q2A")

    assert model.calls == 1


@pytest.mark.asyncio
async def test_정상_empty_output을_빈_성공으로_보존한다() -> None:
    model = CapturingModel(reply=RawModelOutput(deltas=[]))

    result = await _classifier(model).classify(_snapshot(), run_key="0K9GVJT2C4Q2A")

    assert result.deltas == ()
    assert result.drops == ()
    assert result.raw_delta_count == 0
    assert result.semantic_unit_count == 0
    assert result.partial_invalid is False
    assert result.raw_delta_saturated is False
    assert result.semantic_unit_saturated is False
    assert result.model_version == "model-v1/low"
    digest = hashlib.sha256(b"system prompt").hexdigest()
    assert result.prompt_version == f"sha256:{digest}"
    assert cast(dict[str, Any], model.configs[0])["metadata"]["prompt_version"] == (
        result.prompt_version
    )
    assert result.tokenizer_version == "test:word"
    assert result.shortlist[0].channel is SelectionChannel.RECENT


def test_policy와_model_spec의_prompt가_다르면_조립을_거부한다() -> None:
    model = CapturingModel()

    with pytest.raises(ValueError, match="prompt"):
        LiveContextClassifier(
            cast(BaseChatModel, model),
            StaticPrompts({"other/prompt": "system prompt"}),
            WordCodec(),
            ClassificationPolicy(prompt="other/prompt"),
            NodeSpec(model="model-v1", effort=Effort.LOW, prompt="live/context-classifier"),
        )

    assert model.calls == 0


@pytest.mark.asyncio
async def test_production_factory는_canonical_model과_tokenizer를_같이_조립한다() -> None:
    model = CapturingModel()

    class RecordingRegistry:
        def __init__(self) -> None:
            self.requests: list[tuple[NodeSpec, int | None]] = []

        def chat_model(
            self,
            spec: NodeSpec,
            *,
            max_retries: int | None = None,
        ) -> BaseChatModel:
            self.requests.append((spec, max_retries))
            return cast(BaseChatModel, model)

    registry = RecordingRegistry()
    classifier = build_live_context_classifier(
        cast(ModelRegistry, registry),
        StaticPrompts({LIVE_CONTEXT_NODE.prompt: "system prompt"}),
    )

    result = await classifier.classify(_snapshot(), run_key="0K9GVJT2C4Q2A")

    assert registry.requests == [(LIVE_CONTEXT_NODE, 0)]
    assert LIVE_CONTEXT_NODE.model == "gpt-5.6-luna"
    assert LIVE_CONTEXT_NODE.effort is Effort.LOW
    assert result.model_version == "gpt-5.6-luna/low"
    assert result.tokenizer_version.startswith("tiktoken:")


@pytest.mark.asyncio
async def test_production_factory는_주입한_tokenizer를_graph와_공유한다() -> None:
    model = CapturingModel()

    class RecordingRegistry:
        def chat_model(
            self,
            _spec: NodeSpec,
            *,
            max_retries: int | None = None,
        ) -> BaseChatModel:
            assert max_retries == 0
            return cast(BaseChatModel, model)

    classifier = build_live_context_classifier(
        cast(ModelRegistry, RecordingRegistry()),
        StaticPrompts({LIVE_CONTEXT_NODE.prompt: "system prompt"}),
        tokenizer=WordCodec(),
    )

    result = await classifier.classify(_snapshot(), run_key="0K9GVJT2C4Q2A")

    assert result.tokenizer_version == "test:word"
