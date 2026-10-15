"""회의 중 관계 호출 하나입니다. 명제는 `P1…` 로 부르고, 새 명제마다 한 칸(`n`·`p`·`e`)을 받습니다."""

import asyncio
import logging
from typing import Any, Literal

from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.runnables.config import ensure_config, merge_configs
from pydantic import BaseModel, ConfigDict, ValidationError, create_model

from heymoa.application.dto.relations import (
    RelateAnswerDto,
    RelateCellDto,
    RelateRequestDto,
    Stance,
)
from heymoa.application.interfaces.live.errors import LiveModelRetryableError
from heymoa.application.policies.meeting_analysis import MeetingCall
from heymoa.infrastructure.llm.failures import FailureKind, translate
from heymoa.infrastructure.llm.prompts import PromptSource, call_linked
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.template import assemble
from heymoa.infrastructure.observability import ABORTED, ERROR, MODEL, OK, measure

__all__ = ["LangChainRelationLinker", "relate_output", "render_relate_request"]

logger = logging.getLogger(__name__)

_TRANSIENT = frozenset(
    {
        FailureKind.MODEL_UNAVAILABLE,
        FailureKind.PROVIDER_BUSY,
        FailureKind.TIMEOUT,
        FailureKind.CONNECTION,
    }
)
_NO_PARTNER = "-"
_STANCES = {"+": Stance.FOR, "-": Stance.AGAINST, "0": Stance.NEUTRAL}


class _Cell(BaseModel):
    model_config = ConfigDict(extra="forbid")
    n: str
    p: str
    e: Literal["+", "-", "0"]


class _Output(BaseModel):
    model_config = ConfigDict(extra="forbid")
    r: list[_Cell]


class LangChainRelationLinker:
    def __init__(
        self, spec: MeetingCall, attempts: int, models: ModelRegistry, prompts: PromptSource
    ) -> None:
        """
        Args:
            attempts: 못 읽은 답·일시 장애로 다시 부르는 횟수의 상한입니다(안건 확정과 같은 값).
        """
        self._spec = spec
        self._attempts = attempts
        self._models = models
        self._prompts = prompts

    async def link_relations(
        self, request: RelateRequestDto, run_key: str
    ) -> RelateAnswerDto | None:
        labels = {p.id: f"P{n}" for n, p in enumerate(request.proposals, start=1)}
        news = [labels[i] for i in request.new]
        schema = relate_output(news)
        rendered = render_relate_request(request)
        transient: Exception | None = None
        for attempt in range(1, self._attempts + 1):
            try:
                output = await self._call_model(rendered, schema, run_key)
            except asyncio.CancelledError:
                raise
            except Exception as error:
                if translate(error).kind not in _TRANSIENT:
                    raise
                logger.warning("관계 호출 일시 실패: run_key=%s attempt=%s", run_key, attempt)
                transient = error
                continue
            transient = None
            if output is not None and _covers(output, news):
                return _to_answer(output, {v: k for k, v in labels.items()})
            logger.warning("관계 호출 빈 답: run_key=%s attempt=%s", run_key, attempt)
        if transient is not None:
            raise LiveModelRetryableError("관계 호출이 일시 장애로 끝났습니다") from transient
        return None

    async def _call_model(
        self, rendered: str, schema: type[_Output], run_key: str
    ) -> _Output | None:
        with measure("live_relate", run_key) as metrics:
            try:
                with metrics.stage(MODEL):
                    response = await self._invoke(rendered, schema, run_key)
                raw = response.get("raw") if isinstance(response, dict) else None
                metrics.record_usage(getattr(raw, "usage_metadata", None), getattr(raw, "id", None))
            except asyncio.CancelledError:
                metrics.outcome = ABORTED
                raise
            except Exception:
                metrics.outcome = ERROR
                raise
            metrics.outcome = OK
            metrics.mark_output()
        parsed = response.get("parsed") if isinstance(response, dict) else None
        if isinstance(parsed, dict):
            try:
                parsed = schema.model_validate(parsed)
            except ValidationError:
                return (
                    None  # 스키마를 강제하지 않는 공급자의 어긋난 답은 못 읽은 답으로 다시 부릅니다
                )
        return parsed if isinstance(parsed, _Output) else None

    async def _invoke(self, rendered: str, schema: type[_Output], run_key: str) -> Any:
        model = self._models.chat_model(self._spec, max_retries=0)
        config: RunnableConfig = merge_configs(
            ensure_config(), {"run_name": "live-relate", "metadata": {"run_key": run_key}}
        )
        prompt = await self._prompts.resolve(self._spec.prompt)
        config["metadata"] = {**config["metadata"], "prompt_version": prompt.version}
        runnable = model.with_structured_output(
            {"name": "RelateOutput", "schema": schema.model_json_schema()},
            method="json_schema",
            include_raw=True,
        )
        messages = assemble(prompt.text, {"input": rendered}, trailing=HumanMessage)
        async with asyncio.timeout(self._spec.timeout_seconds):
            return await call_linked(runnable, prompt, *messages, (), config)


def render_relate_request(request: RelateRequestDto) -> str:
    labels = {p.id: f"P{n}" for n, p in enumerate(request.proposals, start=1)}
    summaries = "\n".join(
        f"{labels[p.id]} ({p.kind}) {p.content}\n  인용: {p.evidence_text}"
        for p in request.proposals
    )
    candidates = "\n".join(
        f"{labels[n]}: {', '.join(labels[c] for c in request.candidates[n])}" for n in request.new
    )
    news = ", ".join(labels[n] for n in request.new)
    return f"SUMMARIES:\n{summaries}\n\nNEW_SUMMARIES: {news}\n\nRELATION_CANDIDATES:\n{candidates}"


def relate_output(new_labels: Any) -> type[_Output]:
    """새 명제 번호와 보낸 번호만 고를 수 있는 출력 모델입니다."""
    news = tuple(new_labels)
    cell = create_model(
        "_Cell",
        __base__=_Cell,
        n=(Literal.__getitem__(news), ...),
    )
    return create_model("_Output", __base__=_Output, r=(list[cell], ...))


def _to_answer(output: _Output, by_label: dict[str, Any]) -> RelateAnswerDto:
    """번호를 명제 id 로 되돌립니다. 없는 번호를 가리킨 후보는 고르지 않은 것으로 둡니다."""
    return RelateAnswerDto(
        tuple(
            RelateCellDto(
                by_label[c.n],
                None if c.p == _NO_PARTNER else by_label.get(c.p),
                _STANCES[c.e],
            )
            for c in output.r
            if c.n in by_label
        )
    )


def _covers(output: _Output, news: list[str]) -> bool:
    """새 명제마다 정확히 한 칸입니다. 빠지거나 겹치면 못 읽은 답이라 다시 부릅니다 — 받으면 빠진 명제가 본 것으로 남습니다."""
    asked = [cell.n for cell in output.r]
    return sorted(asked) == sorted(news)
