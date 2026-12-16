"""정밀 판정 호출입니다. 추출이 낸 새 명제에 번호를 붙여 싣고 명제마다 유지·종류 변경·버림을 받습니다."""

from collections.abc import Callable, Sequence
from typing import Any

import anyio
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.language_models import BaseChatModel
from langchain_core.runnables import RunnableConfig
from langchain_core.runnables.config import merge_configs

from heymoa.application.dto.live import ChangeDto, LiveSnapshotDto, UtteranceDto
from heymoa.application.policies.classification import PrecisionJudgeSpec
from heymoa.application.services.live.precision import (
    PrecisionJudgement,
    PrecisionOutcome,
    apply_judgements,
    select_precision_items,
)
from heymoa.domain.value_objects.proposals.change import CitationRole
from heymoa.infrastructure.agent.live.graph_state import (
    PRECISION,
    RESULT,
    RUN_KEY,
    SNAPSHOT,
    LiveContextState,
)
from heymoa.infrastructure.agent.live.model_io.invoke import invoke_json
from heymoa.infrastructure.agent.live.model_io.phrases import LivePhrases
from heymoa.infrastructure.agent.live.model_io.precision_output import (
    build_precision_schema,
    parse_precision_output,
)
from heymoa.infrastructure.llm.prompts.cache import cache_key
from heymoa.infrastructure.llm.prompts.source import PromptSource
from heymoa.infrastructure.llm.structured import read_structured
from heymoa.infrastructure.policies.live import configured_model_version

__all__ = ["ModelCallbacks", "ModelPrecisionJudge", "build_precision_node"]

type ModelCallbacks = Callable[[str, str, str], list[BaseCallbackHandler]]
"""(run_key, call, model_version) 입니다. `call` 은 `context`(추출)·`precision`(정밀 판정)입니다."""


class ModelPrecisionJudge:
    def __init__(
        self,
        model: BaseChatModel,
        spec: PrecisionJudgeSpec,
        prompts: PromptSource,
        phrases: LivePhrases,
    ) -> None:
        self.spec = spec
        self.model_version = configured_model_version(spec)
        self._model = model
        self._prompts = prompts
        self._phrases = phrases

    async def judge_items(
        self, snapshot: LiveSnapshotDto, items: Sequence[ChangeDto], config: RunnableConfig
    ) -> dict[int, PrecisionJudgement]:
        """`items` 를 1부터 세는 번호별 판정으로 돌려줍니다."""
        prompt = await self._prompts.resolve(self.spec.prompt)
        response = await invoke_json(
            self._model,
            prompt=prompt,
            rendered=_render_input(snapshot, items, self._phrases),
            schema=build_precision_schema(self.spec.max_items),
            key=cache_key(
                "live-precision", self.model_version, prompt.version, snapshot.note_id.to_string()
            ),
            config=config,
        )
        return parse_precision_output(_parsed(response))


def build_precision_node(judge: ModelPrecisionJudge, model_callbacks: ModelCallbacks) -> Any:
    """새 결정·할 일·현안을 한 호출로 판정하는 노드를 만듭니다. 판정이 실패해도 추출 결과로 진행하고, 취소는 그대로 올립니다."""

    async def node(state: LiveContextState, config: RunnableConfig) -> LiveContextState:
        result = state[RESULT]
        items = select_precision_items(result, judge.spec)
        if not items:
            return {}
        run_key = state[RUN_KEY]
        trace = merge_configs(
            config,
            {
                "run_name": "judge-live-precision",
                "metadata": {"feature": "live_precision_judge", "run_key": run_key},
                "tags": ["live-precision-judge"],
                "callbacks": model_callbacks(run_key, "precision", judge.model_version),
            },
        )
        try:
            with anyio.fail_after(judge.spec.timeout_seconds):
                judged = await judge.judge_items(state[SNAPSHOT], items, trace)
        except Exception as error:  # noqa: BLE001
            return {PRECISION: PrecisionOutcome(result, error=type(error).__name__)}
        outcome = apply_judgements(result, items, judged)
        return {RESULT: outcome.result, PRECISION: outcome}

    return node


def _render_input(
    snapshot: LiveSnapshotDto, items: Sequence[ChangeDto], phrases: LivePhrases
) -> str:
    """앞 맥락과 이번 발화, 판정할 명제를 번호와 근거 발화 번호로 씁니다."""
    return "\n".join(
        [
            phrases.precision_window,
            *(_line(line) for line in snapshot.window),
            phrases.precision_batch,
            *(_line(line) for line in snapshot.batch),
            phrases.precision_items,
            *(_item(number, change, phrases) for number, change in enumerate(items, 1)),
        ]
    )


def _line(line: UtteranceDto) -> str:
    return f"[{line.sequence}] {line.text}"


def _item(number: int, change: ChangeDto, phrases: LivePhrases) -> str:
    evidence = ", ".join(
        str(c.utterance.sequence) for c in change.citations if c.role is not CitationRole.REFERENCES
    )
    kind = change.kind.value if change.kind is not None else "?"
    return f"{number}. {kind} · {phrases.precision_evidence} [{evidence}] · {change.content or ''}"


def _parsed(response: Any) -> object:
    return read_structured(response)
