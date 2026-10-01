import asyncio
import hashlib
import json
from collections.abc import Callable
from dataclasses import replace
from typing import Any, cast
from uuid import UUID

import httpx
import openai
import pytest
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult
from langchain_core.runnables import RunnableLambda

from heymoa.application.dto.live import LiveSnapshot, Proposal, Utterance
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.live.errors import LiveAuthError
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.application.policies.nodes import Effort, NodeSpec
from heymoa.domain.value_objects.change import Operation
from heymoa.domain.value_objects.proposal import ProposalKind, SelectionChannel
from heymoa.infrastructure.agent.live import classifier as classifier_module
from heymoa.infrastructure.agent.live.classifier import (
    LiveContextClassifier,
    build_live_context_classifier,
)
from heymoa.infrastructure.agent.live.model_io.candidate_output import RawCandidateOutput
from heymoa.infrastructure.agent.live.model_io.output import RawOutput
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.observability.live_classifier import LiveClassifierObserver
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.ports import SnapshotShortlistIndex

DEPLOYED = load_policies().live.context
SPEC = NodeSpec(model="test/model-v1", effort=Effort.NONE, prompt="live/context")
PROMPTS = StaticPrompts({"live/context": "system prompt"})
CANDIDATE_PROMPTS = StaticPrompts(
    {
        "live/candidate": (
            "# candidate\n{{proposition_definitions}}\n# input\n{{dynamic_live_context}}"
        )
    }
)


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
    def __init__(self, reply: Any = None, error: Exception | None = None) -> None:
        self.reply = reply
        self.error = error
        self.calls = 0
        self.configs: list[object] = []
        self.messages: list[str] = []
        self.structured_options: list[dict[str, object]] = []
        self.structured_schemas: list[Any] = []

    def with_structured_output(self, schema: object, **kwargs: object) -> "CapturingModel":
        self.structured_schemas.append(schema)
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


def _segment(sequence: int, text: str) -> Utterance:
    ids = ("0HZX2K7M9Q4AH", "0K9GVJT2C4Q1Z")
    return Utterance(parse_tsid(ids[sequence - 1]), sequence, text, None)


def _candidate(**overrides: Any) -> Proposal:
    values: dict[str, Any] = {
        "id": parse_tsid("0K9GVJT2C4Q2B"),
        "revision": 3,
        "kind": ProposalKind.DECISION,
        "content": "목요일에 배포한다",
        "closed": False,
        "created_sequence": 1,
        "last_evidence_sequence": 1,
    }
    values.update(overrides)
    return Proposal(**values)


def _snapshot() -> LiveSnapshot:
    return LiveSnapshot(
        note_id=parse_tsid("0K9GVJT2C4Q2A"),
        meeting_ended=False,
        max_sequence=1,
        boundary_sequence=None,
        from_sequence=1,
        to_sequence=1,
        context_from_sequence=None,
        window=(),
        batch=(_segment(1, "금요일에 배포한다"),),
        proposals=(_candidate(),),
    )


def _output(
    *,
    creates: list[dict[str, Any]] | None = None,
    updates: list[dict[str, Any]] | None = None,
) -> RawOutput:
    return RawOutput.model_validate(
        {"analysis": "봅니다", "creates": creates or [], "updates": updates or []}
    )


def _create(**extra: Any) -> dict[str, Any]:
    value: dict[str, Any] = {
        "kind": "DECISION",
        "content": "금요일에 배포한다",
        "answers": None,
        "evidence": [{"role": "SUPPORTS", "line": 1}],
        "references": [],
    }
    value.update(extra)
    return value


def _candidate_output() -> RawCandidateOutput:
    return RawCandidateOutput.model_validate(
        {
            "clusters": [
                {
                    "ordinal": 1,
                    "batch_lines": [1],
                    "window_lines": [],
                    "role": "PROPOSITION_CANDIDATE",
                }
            ],
            "drafts": [
                {
                    "ordinal": 1,
                    "cluster": 1,
                    "verdict": "ACCEPT",
                    "reason": None,
                    "kind": "DECISION",
                    "content": "금요일에 배포한다",
                    "qualifier": {
                        "subject": None,
                        "action_or_state": "배포한다",
                        "target": None,
                        "modality": None,
                        "condition": None,
                        "time": "금요일",
                        "scope": None,
                    },
                    "evidence": [{"line": 1, "role": "SUPPORTS"}],
                    "references": [],
                }
            ],
            "transitions": [
                {
                    "group": 1,
                    "result": 1,
                    "drafts": [1],
                    "operation": "CREATE",
                    "target": None,
                    "expected_target_revision": None,
                }
            ],
        }
    )


def _classifier(
    model: CapturingModel,
    callbacks: Callable[[], list[Any]] = list,
    model_observer: LiveClassifierObserver | None = None,
    policy: ClassificationPolicy | None = None,
    prompts: StaticPrompts = PROMPTS,
) -> LiveContextClassifier:
    selected_policy = policy or ClassificationPolicy(max_window_tokens=300)
    return LiveContextClassifier(
        cast(BaseChatModel, model),
        SPEC.model_copy(update={"prompt": selected_policy.prompt}),
        prompts,
        WordCodec(),
        selected_policy,
        callbacks,
        index=SnapshotShortlistIndex(_snapshot().proposals),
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
        self.cycles: list[dict[str, object]] = []

    def completed(self, **values: object) -> None:
        self.completed_calls.append(values)

    def failed(self, **values: object) -> None:
        raise AssertionError(values)

    def classified(self, **values: object) -> None:
        self.cycles.append(values)


class Monotonic:
    def __init__(self, *values: float) -> None:
        self._values = iter(values)

    def __call__(self) -> float:
        return next(self._values)


# --- 입력과 스키마 ------------------------------------------------------


@pytest.mark.asyncio
async def test_candidate_형식은_schema_parser_compiler를_한_경로로_사용한다() -> None:
    model = CapturingModel(_candidate_output())
    policy = ClassificationPolicy(
        max_window_tokens=300,
        output_format="candidate",
        prompt="live/candidate",
    )

    result = await _classifier(model, policy=policy, prompts=CANDIDATE_PROMPTS).classify(
        _snapshot(), run_key="attempt_candidate"
    )

    schema = model.structured_schemas[0]["schema"]
    assert tuple(schema["properties"]) == ("clusters", "drafts", "transitions")
    assert model.calls == 1
    assert result.drops == ()
    assert len(result.changes) == 1
    assert result.changes[0].operation is Operation.CREATE
    assert result.changes[0].content == "금요일에 배포한다"
    assert "# 명제 정의" in model.messages[0]
    assert "{{proposition_definitions}}" not in model.messages[0]
    assert "{{dynamic_live_context}}" not in model.messages[0]


@pytest.mark.asyncio
async def test_스키마는_cycle이_달라도_같다() -> None:
    """캐시 prefix 가 이것에 걸립니다. 스키마가 메시지보다 앞이라 여기가 흔들리면
    그 뒤가 전부 무효가 됩니다."""
    model = CapturingModel(_output())
    classifier = _classifier(model)
    other = replace(
        _snapshot(),
        batch=(_segment(1, "전혀 다른 발화"),),
        proposals=(
            _candidate(content="다른 후보"),
            _candidate(id=parse_tsid("0K9GVJT2C4Q2C")),
        ),
    )

    await classifier.classify(_snapshot(), run_key="attempt_1")
    await classifier.classify(other, run_key="attempt_2")

    first, second = (json.dumps(item, sort_keys=True) for item in model.structured_schemas)
    assert first == second


@pytest.mark.asyncio
async def test_with_structured_output_옵션을_고정한다() -> None:
    """tool 이 아니라 `text.format` 으로 나갑니다 — 출력 모양이 하나뿐입니다."""
    model = CapturingModel(_output())

    await _classifier(model).classify(_snapshot(), run_key="attempt_1")

    options = model.structured_options[0]
    assert options["method"] == "json_schema"
    assert (options["strict"], options["include_raw"]) == (True, True)
    assert options["prompt_cache_key"]


@pytest.mark.asyncio
async def test_model에는_id를_숨기고_슬롯과_line만_보낸다() -> None:
    model = CapturingModel(_output(creates=[_create()]))

    result = await _classifier(model).classify(_snapshot(), run_key="0K9GVJT2C4Q2A")

    sent = model.messages[0]
    assert "0K9GVJT2C4Q2B" not in sent
    assert "0HZX2K7M9Q4AH" not in sent
    assert '"slot":1' in sent
    assert '"line":1' in sent
    assert model.calls == 1
    assert result.changes[0].operation is Operation.CREATE
    assert result.changes[0].target is None


@pytest.mark.asyncio
async def test_슬롯은_shortlist_순서로_전역_ordinal에_되돌아간다() -> None:
    """모델이 낸 `target: 1` 은 "후보 1번"이 아니라 "shortlist 첫 칸"입니다."""
    model = CapturingModel(
        _output(
            updates=[
                {
                    "target": 1,
                    "mode": "CONFIRM",
                    "content": None,
                    "evidence": [{"role": "SUPPORTS", "line": 1}],
                    "references": [],
                }
            ]
        )
    )

    result = await _classifier(model).classify(_snapshot(), run_key="attempt_1")

    assert result.changes[0].operation is Operation.REAFFIRM


# --- 추적 --------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_key는_tsid로_해석하지_않고_원문을_trace에_보존한다() -> None:
    model = CapturingModel(_output())

    await _classifier(model).classify(_snapshot(), run_key="attempt_retry-1")

    config = cast(dict[str, Any], model.configs[0])
    assert config["metadata"]["run_key"] == "attempt_retry-1"


@pytest.mark.asyncio
async def test_model_callback은_기존_classifier_callback과_함께_전달한다() -> None:
    own = RecordingHandler()
    model = CapturingModel(_output())

    await _classifier(model, callbacks=lambda: [own]).classify(_snapshot(), run_key="attempt_1")

    config = cast(dict[str, Any], model.configs[0])
    handlers = cast(Any, config["callbacks"]).handlers
    assert own in handlers
    assert any(isinstance(handler, classifier_module._LiveModelHandler) for handler in handlers)


@pytest.mark.asyncio
async def test_classifier_callback은_부모_trace를_상속하지_않고_자기_graph만_기록한다() -> None:
    parent, own = RecordingHandler(), RecordingHandler()
    classifier = _classifier(CapturingModel(_output()), callbacks=lambda: [own])

    async def invoke(_: str) -> None:
        await classifier.classify(_snapshot(), run_key="attempt_1")

    await RunnableLambda(invoke).ainvoke(
        "start",
        config={"run_name": "outer", "callbacks": [parent]},
    )

    assert parent.chain_names == ["outer"]
    assert own.chain_names.count("LangGraph") == 1
    assert [
        name
        for name in own.chain_names
        if name in ("build-context", "retrieve", "invoke-model", "validate-resolve")
    ] == ["build-context", "retrieve", "invoke-model", "validate-resolve"]


@pytest.mark.asyncio
async def test_classifier_callback_factory는_호출마다_새로_평가한다() -> None:
    handlers: list[RecordingHandler] = []

    def callbacks() -> list[Any]:
        handler = RecordingHandler()
        handlers.append(handler)
        return [handler]

    classifier = _classifier(CapturingModel(_output()), callbacks=callbacks)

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
        "context",
        "test/model-v1/none",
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
            "call": "context",
            "model_version": "test/model-v1/none",
            "model_ms": 1250,
            "usage": {
                "input_tokens": 100,
                "output_tokens": 30,
                "total_tokens": 130,
            },
            "provider_request_id": "resp_1",
        }
    ]


# --- 실패와 조립 --------------------------------------------------------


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
    model = CapturingModel(error=ValueError("top-level parse failed"))

    with pytest.raises(ValueError, match="top-level parse failed"):
        await _classifier(model).classify(_snapshot(), run_key="0K9GVJT2C4Q2A")

    assert model.calls == 1


@pytest.mark.asyncio
async def test_정상_empty_output을_빈_성공으로_보존한다() -> None:
    model = CapturingModel(_output())

    result = await _classifier(model).classify(_snapshot(), run_key="0K9GVJT2C4Q2A")

    assert result.changes == ()
    assert result.drops == ()
    assert result.raw_delta_count == 0
    assert result.semantic_unit_count == 0
    assert result.partial_invalid is False
    assert result.raw_delta_saturated is False
    assert result.semantic_unit_saturated is False
    assert result.model_version == "test/model-v1/none"
    digest = hashlib.sha256(b"system prompt").hexdigest()
    assert result.prompt_version == f"sha256:{digest}"
    assert result.tokenizer_version == "test:word"
    assert result.model_input.proposals[0].channel is SelectionChannel.SURFACE


def test_policy와_model_spec의_prompt가_다르면_조립을_거부한다() -> None:
    model = CapturingModel()

    with pytest.raises(ValueError, match="prompt"):
        LiveContextClassifier(
            cast(BaseChatModel, model),
            SPEC.model_copy(update={"prompt": "other/prompt"}),
            PROMPTS,
            WordCodec(),
            ClassificationPolicy(),
            index=SnapshotShortlistIndex(),
        )

    assert model.calls == 0


@pytest.mark.asyncio
async def test_production_factory는_canonical_model과_tokenizer를_같이_조립한다() -> None:
    model = CapturingModel(_output())

    class RecordingRegistry:
        def __init__(self) -> None:
            self.requests: list[tuple[NodeSpec, int | None, int | None]] = []

        def chat_model(
            self,
            spec: NodeSpec,
            *,
            max_retries: int | None = None,
            output_token_limit: int | None = None,
        ) -> BaseChatModel:
            self.requests.append((spec, max_retries, output_token_limit))
            return cast(BaseChatModel, model)

    registry = RecordingRegistry()
    classifier = build_live_context_classifier(
        cast(ModelRegistry, registry),
        StaticPrompts({DEPLOYED.prompt: "system prompt"}),
        DEPLOYED,
        SnapshotShortlistIndex(_snapshot().proposals),
        window_lines=40,
    )

    result = await classifier.classify(_snapshot(), run_key="0K9GVJT2C4Q2A")

    assert registry.requests == [(DEPLOYED, 0, DEPLOYED.output_token_limit)]
    assert DEPLOYED.effort is Effort.MINIMAL, (
        "gpt-6-luna 는 `none` 에서 JSON 대신 생각 글을 내는 응답이 있어 `minimal` 로 둡니다"
    )
    assert result.model_version == f"{DEPLOYED.model}/minimal"
    assert result.tokenizer_version.startswith("tiktoken:")


@pytest.mark.asyncio
async def test_production_factory는_candidate_output_format을_graph에_전달한다() -> None:
    model = CapturingModel(_candidate_output())
    deployed = DEPLOYED.model_copy(
        update={"output_format": "candidate", "prompt": "live/candidate"}
    )

    class Registry:
        def chat_model(self, _spec: NodeSpec, **_kwargs: object) -> BaseChatModel:
            return cast(BaseChatModel, model)

    classifier = build_live_context_classifier(
        cast(ModelRegistry, Registry()),
        CANDIDATE_PROMPTS,
        deployed,
        SnapshotShortlistIndex(_snapshot().proposals),
        tokenizer=WordCodec(),
        window_lines=40,
    )

    result = await classifier.classify(_snapshot(), run_key="attempt_candidate")

    assert result.changes[0].operation is Operation.CREATE
    assert tuple(model.structured_schemas[0]["schema"]["properties"]) == (
        "clusters",
        "drafts",
        "transitions",
    )


@pytest.mark.asyncio
async def test_production_factory는_주입한_tokenizer를_graph와_공유한다() -> None:
    model = CapturingModel(_output())

    class RecordingRegistry:
        def chat_model(
            self,
            _spec: NodeSpec,
            *,
            max_retries: int | None = None,
            output_token_limit: int | None = None,
        ) -> BaseChatModel:
            assert (max_retries, output_token_limit) == (0, DEPLOYED.output_token_limit)
            return cast(BaseChatModel, model)

    classifier = build_live_context_classifier(
        cast(ModelRegistry, RecordingRegistry()),
        StaticPrompts({DEPLOYED.prompt: "system prompt"}),
        DEPLOYED,
        SnapshotShortlistIndex(_snapshot().proposals),
        window_lines=40,
        tokenizer=WordCodec(),
    )

    result = await classifier.classify(_snapshot(), run_key="0K9GVJT2C4Q2A")

    assert result.tokenizer_version == "test:word"


@pytest.mark.asyncio
async def test_cycle_단면을_관측자에게_넘긴다() -> None:
    """**모델 호출 지표만으로는 이 lane 을 못 읽습니다.**

    호출이 성공해도 낸 것이 0 이거나 전부 버려질 수 있고, 그 둘은 값이 다릅니다.
    """
    observer = RecordingModelObserver()
    classifier = _classifier(
        CapturingModel(_output()), model_observer=cast(LiveClassifierObserver, observer)
    )

    result = await classifier.classify(_snapshot(), run_key="0K9GVJT2C4Q2A")

    assert observer.cycles[0]["result"] is result


@pytest.mark.asyncio
async def test_provider_401은_LiveAuthError로_번역한다() -> None:
    """**여기가 끊기면 lane 이 안 섭니다.**

    실행 계층은 `LiveAuthError` 만 보고 `BLOCKED_AUTH` 로 갑니다. provider 예외 타입이나
    판정이 바뀌어 원문이 그대로 새면, 그 뒤로는 poll 간격으로 유료 호출이 반복됩니다.
    """
    model = CapturingModel(
        error=openai.AuthenticationError(
            "invalid api key",
            response=httpx.Response(401, request=httpx.Request("POST", "https://x/v1/responses")),
            body=None,
        )
    )

    with pytest.raises(LiveAuthError):
        await _classifier(model).classify(_snapshot(), run_key="0K9GVJT2C4Q2A")


@pytest.mark.asyncio
async def test_잔액_소진은_lane을_세우지_않고_이_cycle만_실패한다() -> None:
    """**`LiveAuthError` 로 번역하면 lane 이 `BLOCKED_AUTH` 로 서고 되살릴 장치가 필요해집니다.**

    거절은 과금되지 않습니다. 원문을 그대로 올려 이 cycle 만 버리면, 충전한 뒤 다음
    주기가 저절로 통과합니다. 스트림 중 오류라 상태 코드가 없고 본문에만 실립니다.
    """
    model = CapturingModel(
        error=openai.APIError(
            "credits exhausted",
            httpx.Request("POST", "https://gw.example/api/v1/responses"),
            body={"code": 402, "message": "insufficient credits"},
        )
    )

    with pytest.raises(openai.APIError, match="credits exhausted"):
        await _classifier(model).classify(_snapshot(), run_key="0K9GVJT2C4Q2A")
