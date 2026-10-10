"""채팅 workflow의 케이스 로더와 실행기입니다."""

from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import asdict, replace
from pathlib import Path

from langchain_core.callbacks import BaseCallbackHandler

from benchmarks.cassette.registry import CassetteRegistry
from benchmarks.chat.cases import ChatCase, load_cases
from benchmarks.chat.run import run_case
from benchmarks.chat.runtime.indexed_search import open_case_index
from benchmarks.chat.runtime.search import FakeSearch
from benchmarks.datasets.card import load_card
from benchmarks.datasets.loading import Origin
from benchmarks.experiment.definition import Workflow
from benchmarks.experiment.recording import Row
from benchmarks.experiment.workflows.port import CaseSet, RunContext
from heymoa.application.interfaces.proposal_search import ProposalReader
from heymoa.application.interfaces.transcript_search import TranscriptReader
from heymoa.application.interfaces.web_search import WebSearch
from heymoa.infrastructure.llm.prompts import StaticPrompts

SearchFor = Callable[[ChatCase], Awaitable[TranscriptReader]]
"""케이스 하나가 쓸 전사 검색을 만듭니다."""

type Searches = tuple[SearchFor, ProposalReader | None]
"""케이스마다의 전사 검색과, 조건 하나 동안 같이 쓰는 명제 검색입니다. 대역 모드는 명제 검색이 없습니다."""


def load_chat_cases(dataset: str, root: Path) -> CaseSet[ChatCase]:
    card = load_card(dataset, root=root)
    cases = load_cases(root / "samples" / card.name)
    return CaseSet(Origin.SAMPLES.value, tuple(cases.items()))


class ChatAdapter:
    """채팅 케이스를 여러 턴으로 실행합니다."""

    async def rows(self, cases: CaseSet[ChatCase], run: RunContext) -> AsyncGenerator[Row]:
        prompts = StaticPrompts(run.policies.prompt_fallbacks)
        async with _searches(run) as (search_for, proposals):
            for case_id, original in cases.cases:
                case = replace(original, note_state=run.note_state)
                row: Row = {
                    "condition": run.condition,
                    "case_id": case_id,
                    "workflow": Workflow.CHAT.value,
                }
                yield row | await _chat(case, run, prompts, search_for, proposals)


@asynccontextmanager
async def _searches(run: RunContext) -> AsyncIterator[Searches]:
    """조건 하나 동안 쓸 검색입니다. 색인이 있으면 실물, 없으면 대역입니다."""
    if run.index is None:
        chat = run.settings.chat

        async def double(case: ChatCase) -> TranscriptReader:
            return FakeSearch.from_case(
                case,
                min_term_chars=chat.search_min_term_chars,
                line_interval_ms=chat.note_line_interval_ms,
            )

        yield double, None
        return
    index = run.index
    line_interval_ms = run.settings.chat.note_line_interval_ms
    async with open_case_index(
        index.database_url, index.embeddings, run.policies, line_interval_ms
    ) as opened:
        yield opened.search_for, opened.proposals


async def _chat(
    case: ChatCase,
    run: RunContext,
    prompts: StaticPrompts,
    search_for: SearchFor,
    proposals: ProposalReader | None,
) -> Row:
    try:
        # 색인 실패도 그 케이스의 실패로 남깁니다. 다음 케이스는 계속 돕니다.
        search = await search_for(case)
        turns = await run_case(
            case,
            policies=run.policies,
            models=run.models,
            prompts=prompts,
            callbacks=_no_callbacks,
            settings=run.settings.chat,
            search=search,
            proposals=proposals,
            web=_web_search(run, prompts),
        )
    except Exception as error:  # noqa: BLE001 — 실패를 기록하고 다음 케이스로 갑니다.
        return {"ok": False, "error": f"{type(error).__name__}: {error}"}
    failed = [turn.failed for turn in turns if turn.failed]
    outcome: Row = {"ok": not failed, "turns": [asdict(turn) for turn in turns]}
    return outcome | {"error": failed[0]} if failed else outcome


def _web_search(run: RunContext, prompts: StaticPrompts) -> WebSearch | None:
    """카세트를 문 레지스트리면 웹 검색도 그 transport 로 나갑니다. 아니면 웹 검색 없이 돕니다."""
    if not isinstance(run.models, CassetteRegistry):
        return None
    return run.models.web_search(run.policies.chat.web_search, prompts)


def _no_callbacks() -> list[BaseCallbackHandler]:
    """운영 trace와 실험 기록을 섞지 않습니다."""
    return []
