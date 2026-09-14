"""채팅 workflow의 케이스 로더와 실행기입니다."""

from collections.abc import AsyncGenerator
from dataclasses import asdict
from pathlib import Path

from langchain_core.callbacks import BaseCallbackHandler

from benchmarks.chat.cases import ChatCase, load_cases
from benchmarks.chat.run import run_case
from benchmarks.datasets.card import load_card
from benchmarks.datasets.loading import Origin
from benchmarks.experiment.definition import Workflow
from benchmarks.experiment.recording import Row
from benchmarks.experiment.workflows.port import CaseSet, RunContext
from heymoa.infrastructure.llm.prompts import StaticPrompts


def load_chat_cases(dataset: str, root: Path) -> CaseSet[ChatCase]:
    card = load_card(dataset, root=root)
    cases = load_cases(root / "samples" / card.name)
    return CaseSet(Origin.SAMPLES.value, tuple(cases.items()))


class ChatAdapter:
    """채팅 케이스를 여러 턴으로 실행합니다."""

    async def rows(self, cases: CaseSet[ChatCase], run: RunContext) -> AsyncGenerator[Row]:
        prompts = StaticPrompts(run.policies.prompt_fallbacks)
        for case_id, case in cases.cases:
            row: Row = {
                "condition": run.condition,
                "case_id": case_id,
                "workflow": Workflow.CHAT.value,
            }
            yield row | await _chat(case, run, prompts)


async def _chat(case: ChatCase, run: RunContext, prompts: StaticPrompts) -> Row:
    try:
        turns = await run_case(
            case,
            policies=run.policies,
            models=run.models,
            prompts=prompts,
            callbacks=_no_callbacks,
            settings=run.settings.chat,
        )
    except Exception as error:  # noqa: BLE001 — 실패를 기록하고 다음 케이스로 갑니다.
        return {"ok": False, "error": f"{type(error).__name__}: {error}"}
    failed = [turn.failed for turn in turns if turn.failed]
    outcome: Row = {"ok": not failed, "turns": [asdict(turn) for turn in turns]}
    return outcome | {"error": failed[0]} if failed else outcome


def _no_callbacks() -> list[BaseCallbackHandler]:
    """운영 trace와 실험 기록을 섞지 않습니다."""
    return []
