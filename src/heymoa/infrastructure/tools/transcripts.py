"""전사 도구 둘. 운영 전사 색인(의미·표면 두 축)을 질의 여럿으로 찾아 조각마다 후보 줄 하나를 돌려주고
(`transcripts_search`), 고른 줄의 시각에서 한 걸음 읽습니다(`transcript_hop`).

찾기는 작게, 읽기는 골라서 합니다. 후보 줄은 짧아 한 결과에 많이 실리고, 앞뒤 맥락은 고른 것만 읽습니다.
한 걸음은 앞뒤 줄과 같은 회의에서 찾는 것과 가까운 상위 줄만 실어, 전사를 통째로 읽지 않고 다음 시각을 고르게 합니다.
"""

import logging
from collections.abc import Mapping, Sequence
from typing import Any

from langchain.tools import ToolRuntime, tool
from langchain_core.tools import BaseTool

from heymoa.application.dto.notes import (
    LineBudgetDto,
    NoteBriefDto,
    NoteSnapshotDto,
    SpokenLineDto,
    WorkspaceNotesDto,
)
from heymoa.application.dto.turn_events import ToolTarget
from heymoa.application.interfaces.transcript_search import RetrievedHitDto, TranscriptReader
from heymoa.application.policies.chat import RenderingLimits
from heymoa.application.services.chat.chat_references import ChatReferences
from heymoa.application.services.chat.search.passages import fuse_hits, open_windows, pick_lines
from heymoa.application.services.chat.search.scoped_search import search_scope_first
from heymoa.application.services.failure_sites import failure_where
from heymoa.domain.exceptions import ContextUnavailableError, DomainError
from heymoa.domain.value_objects.search import NoteScopeVo
from heymoa.infrastructure.observability.retrieval import record_channels
from heymoa.infrastructure.rendering import transcripts
from heymoa.infrastructure.tools.card_texts import card_text
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.result import ToolResult, failed_with, succeeded_with
from heymoa.infrastructure.tools.search_args import (
    run_queries,
    to_note_ids,
    to_queries,
)
from heymoa.infrastructure.tools.spec import ToolSpec, to_one_line
from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["HOP", "build_transcript_hop", "tool_specs"]

logger = logging.getLogger(__name__)

HOP = "transcript_hop"

NO_QUERY = "찾을 말을 queries 에 하나 이상 넣어 다시 부릅니다."
UNKNOWN_NOTES = (
    "notes 에 이 턴의 목록에 없는 번호가 있습니다. 지도나 노트 목록의 N 번호를 넘기세요."
)
UNKNOWN_NOTE = (
    "그 번호의 회의록이 이 턴의 목록에 없습니다. 지도·노트 목록·검색 결과의 N 번호를 넘기세요."
)
NOT_IN_WORKSPACE = "그 회의록은 이 워크스페이스에 없습니다."
NOTES_UNAVAILABLE = "회의록 목록을 지금 읽지 못했습니다. 같은 호출을 반복하지 않고, 목록을 확인하지 못했다고 보고합니다."
NOTE_UNAVAILABLE = "이 회의의 전사를 지금 읽지 못했습니다. 같은 호출을 반복하지 않고, 발언이 없다는 뜻이 아니라 읽기 실패라고 보고합니다."
NO_TIME = 'at 에 출발 시각을 `분:초` 로 넣어 다시 부릅니다. 검색 결과나 명제 이력 줄의 시각입니다. 예: at="41:20"'
NO_TRANSCRIPT = "이 회의는 전사가 아직 없습니다."
OUT_OF_RANGE = "{stamps} 시각은 이 회의 전사({first}~{last})에 없어 열지 못했습니다."
NEAR_HEAD = "### 찾는 것과 가까운 줄 (가까운 순)"
NEAR_UNAVAILABLE = (
    "같은 회의에서 가까운 줄은 검색이 답하지 않아 싣지 못했습니다. 앞뒤 줄만 실었습니다."
)
NOT_INDEXED = (
    "{labels} 회의는 전사 색인이 아직 없어 찾지 못했습니다. 그 회의에 그런 말이 없다는 뜻이 아닙니다. "
    "색인으로 확인하지 못했다고 보고합니다. 그 회의의 분석이 질문에 필요할 때만 meeting_summary로 읽습니다."
)


def build_transcripts_search(deps: ToolDeps, limits: RenderingLimits) -> BaseTool:
    budget = LineBudgetDto(limits.search_hits, limits.found_line_chars, limits.tool_result_chars)

    @tool("transcripts_search", response_format="content_and_artifact")
    async def transcripts_search(
        queries: list[str], runtime: ToolRuntime[AgentContext], notes: list[str] | None = None
    ) -> tuple[str, ToolResult]:
        """회의 전사에서 그 말이 나온 자리를 찾아, 찾은 자리마다 후보 줄 하나를 회의마다 돌려줍니다.

        언제 부르나: 누가 무엇을 말했는지, 정확한 원문, 분석에 없는 세부를 찾을 때입니다.
        회의 전체의 결론은 meeting_summary, 결정·할 일의 최신 상태와 번복은 proposals_search 가 맞습니다.

        인자:
        - queries: 찾을 말 1~3개. 원 질문의 핵심어와, 뜻이 같은 다른 표현을 같이 넣으면 한 번에
          찾습니다. 예: ["스토어 제출일", "앱 심사 마감", "언제 올리기로"]
        - notes: 이 회의들 안에서만 찾을 때의 회의록 번호. 비우면 붙인 범위를 먼저, 모자라면
          워크스페이스 전체를 찾습니다. 예: ["N2"]

        결과 읽기: 회의 머리 `### [N2] 제목 (날짜)` 아래 `[N2 41:20] 화자: 말` 줄이 관련도 순서로 옵니다.
        긴 줄은 잘렸습니다. 같은 것에 대한 말이 여러 번이면 시각이 늦은 것이 지금 기준입니다. 0건이면 그
        말이 없었다는 뜻은 아닙니다. 새 항목·인용 위치·관계·미확인 회의처럼 구체적인 단서가
        있을 때만 그 범위를 확인하고, 없으면 검색한 범위에서 찾지 못했다고 보고합니다. 「일부만」
        안내가 붙으면 전체 확인으로 보고하지 않습니다.
        """
        asked = to_queries(queries)
        if not asked:
            return failed_with(NO_QUERY)
        context = runtime.context
        # 이 목록이 곧 검색 경계입니다. 여기 없는 노트는 결과에 못 나옵니다.
        allowed = await context.sources.workspace_notes(context.turn.workspace_id)
        chosen = to_note_ids(notes, allowed, context.references)
        if chosen is None:
            return failed_with(UNKNOWN_NOTES)
        per_query, partial = await run_queries(
            asked,
            lambda query: context.read(
                _search(deps.search, allowed, context, chosen, query, budget.hits)
            ),
        )
        found = fuse_hits(per_query)[: budget.hits]
        # 어느 인출 레인이 올렸는지 개수만 남깁니다. 질의도 결과 본문도 안 싣습니다.
        record_channels(found)
        if not found:
            return succeeded_with(
                "",
                found=0,
                notice=f"{partial} {await _nothing_found(deps, chosen, context)}".strip(),
            )
        return await _render(found, asked, allowed, context, budget, partial, deps.phrases)

    return transcripts_search


async def _search(
    search: TranscriptReader,
    allowed: WorkspaceNotesDto,
    context: AgentContext,
    chosen: tuple[str, ...],
    query: str,
    want: int,
) -> list[RetrievedHitDto]:
    """`notes` 를 줬으면 그 회의들 안에서, 아니면 붙인 범위를 먼저 채우고 워크스페이스로 넓혀 찾습니다.

    ★ **범위는 힌트입니다.** 붙인 범위가 검색 집합을 닫으면 「옆 회의록에 답이 있는데 없다고 답하는」
    턴이 됩니다. 넓힌 것은 결과의 회의가 `read_notes` 에 서는 것으로 사용자에게 알립니다.
    """
    if chosen:
        return await search.find_similar(NoteScopeVo(chosen), query, want)
    return await search_scope_first(search, allowed, context.turn, query, want)


async def _nothing_found(deps: ToolDeps, chosen: tuple[str, ...], context: AgentContext) -> str:
    """좁힌 회의 중 색인이 아직 없는 것이 있으면 그 사실을, 아니면 못 찾았다는 안내를 돌려줍니다."""
    if not chosen:
        return deps.phrases[transcripts.NOTHING_FOUND]
    indexed = await context.read(deps.search.find_indexed_notes(chosen))
    unindexed = [each for each in chosen if each not in indexed]
    if not unindexed:
        return deps.phrases[transcripts.NOTHING_FOUND]
    labels = ", ".join(context.references.notes.label_of(each) for each in unindexed)
    return NOT_INDEXED.format(labels=labels)


async def _render(
    found: list[RetrievedHitDto],
    queries: list[str],
    allowed: WorkspaceNotesDto,
    context: AgentContext,
    budget: LineBudgetDto,
    partial: str,
    phrases: Mapping[str, str],
) -> tuple[str, ToolResult]:
    """찾은 조각을 회의마다 묶어 그 회의 전사의 줄로 되짚습니다. 관련도가 높은 회의가 앞에 섭니다."""
    by_note: dict[str, list[RetrievedHitDto]] = {}
    for each in found:
        by_note.setdefault(each.hit.note_id, []).append(each)
    snapshots = [await _read_note(context, note_id) for note_id in by_note]
    picked, omitted = pick_lines(
        [
            (snapshot.lines if snapshot is not None else (), [each.hit for each in hits])
            for hits, snapshot in zip(by_note.values(), snapshots, strict=True)
        ],
        queries,
        budget,
    )
    briefs = {brief.note_id: brief for brief in allowed.notes}
    groups: list[tuple[NoteBriefDto, list[SpokenLineDto]]] = []
    for note_id, lines in zip(by_note, picked, strict=True):
        context.read_notes[note_id] = briefs[note_id].title
        if lines:
            groups.append((briefs[note_id], lines))
    notice = f"{partial} {phrases[transcripts.LINES_FOUND]}".strip()
    unread = ", ".join(
        context.references.notes.label_of(note_id)
        for note_id, snapshot in zip(by_note, snapshots, strict=True)
        if snapshot is None
    )
    if unread:
        notice += f" {unread} 회의는 색인으로 찾았지만 현재 원문과 화자는 확인하지 못했습니다."
    if omitted:
        notice = f"{notice} {phrases[transcripts.LINES_OMITTED].format(count=omitted)}"
    return succeeded_with(
        transcripts.found_lines(groups, context.references), found=len(found), notice=notice
    )


async def _read_note(context: AgentContext, note_id: str) -> NoteSnapshotDto | None:
    """찾은 회의의 전사입니다. 못 읽으면 조각 본문만으로 싣습니다 — 찾은 근거는 버리지 않습니다."""
    try:
        return await context.sources.note(note_id)
    except ContextUnavailableError:
        return None


def build_transcript_hop(search: TranscriptReader, limits: RenderingLimits) -> BaseTool:
    near_budget = LineBudgetDto(
        limits.hop_neighbors, limits.found_line_chars, limits.tool_result_chars
    )

    @tool(HOP, response_format="content_and_artifact")
    async def transcript_hop(
        note: str, at: str, looking_for: str, runtime: ToolRuntime[AgentContext]
    ) -> tuple[str, ToolResult]:
        """회의 하나의 전사에서 한 걸음 읽습니다. 그 시각 앞뒤 줄과, 같은 회의에서 찾는 것과 가까운 줄을 함께 돌려줍니다.

        언제 부르나: transcripts_search 의 후보 줄이나 명제 이력에서 고른 줄의 앞뒤 맥락, 잘린 줄의 전문,
        누가 그 말을 받았거나 뒤집었는지를 볼 때입니다. 결과의 가까운 줄에서 다음에 볼 시각을 골라 다시 부릅니다.

        인자:
        - note: 회의록 번호. 예: note="N1"
        - at: 출발 시각 하나. 후보 줄 `[N1 83:00]` 의 `83:00` 입니다. 예: at="83:00"
        - looking_for: 이 걸음에서 찾는 것 한 줄. 같은 회의에서 이 말과 가까운 줄을 붙입니다. 예: "제출일을 바꾼 이유"

        결과 읽기: 회의 머리 아래 출발 시각 앞뒤 `[분:초] 화자: 말` 줄이 시간순으로 오고, 그 뒤
        「찾는 것과 가까운 줄」이 가까운 순서로 옵니다. 전사에 없는 시각은 안내로 알립니다.
        """
        second = transcripts.parse_stamp(str(at))
        if second is None:
            return failed_with(NO_TIME)
        context = runtime.context
        note_id = context.references.notes.item_at(note)
        if note_id is None:
            return failed_with(UNKNOWN_NOTE)
        try:
            allowed = await context.sources.workspace_notes(context.turn.workspace_id)
            if not allowed.allows(note_id):
                return failed_with(NOT_IN_WORKSPACE)
            snapshot = await context.sources.note(note_id)
        except ContextUnavailableError as error:
            logger.debug(
                "전사를 열지 못했습니다: code=%s %s", type(error).__name__, failure_where(error)
            )
            return failed_with(NOTE_UNAVAILABLE)
        if not snapshot.lines:
            return failed_with(NO_TRANSCRIPT)
        windows, missing = open_windows(snapshot.lines, [second], limits.hop_window_lines)
        if missing:
            return failed_with(_out_of_range(missing, snapshot))
        context.read_notes[note_id] = snapshot.title
        near, notice = await _near_lines(
            search, context, snapshot, windows[0], looking_for, near_budget
        )
        head = _note_head(next(each for each in allowed.notes if each.note_id == note_id), context)
        text = transcripts.opened(head, windows)
        if near:
            text += f"\n\n{transcripts.opened(NEAR_HEAD, [near])}"
        return succeeded_with(text, found=len(near), notice=notice)

    return transcript_hop


async def _near_lines(
    search: TranscriptReader,
    context: AgentContext,
    snapshot: NoteSnapshotDto,
    window: Sequence[SpokenLineDto],
    looking_for: str,
    budget: LineBudgetDto,
) -> tuple[list[SpokenLineDto], str]:
    """그 회의 안에서 찾는 것과 가까운 줄을 검색 순서로, 출발 앞뒤 구간 밖의 것만 `budget.hits` 개까지 고릅니다.

    검색이 내려가도 앞뒤 구간은 이미 열었으니 한 걸음을 버리지 않고 못 찾았다고만 알립니다.
    """
    query = " ".join(looking_for.split())
    if not query:
        return [], ""
    scope = NoteScopeVo((snapshot.note_id,))
    try:
        hits = await context.read(search.find_similar(scope, query, budget.hits + len(window)))
    except DomainError as error:
        logger.debug(
            "가까운 줄을 찾지 못했습니다: code=%s %s", type(error).__name__, failure_where(error)
        )
        return [], NEAR_UNAVAILABLE
    (picked,), _ = pick_lines([(snapshot.lines, [each.hit for each in hits])], [query], budget)
    first, last = window[0].start_ms, window[-1].start_ms
    return [line for line in picked if not first <= line.start_ms <= last][: budget.hits], ""


def _out_of_range(missing: list[int], snapshot: NoteSnapshotDto) -> str:
    return OUT_OF_RANGE.format(
        stamps=", ".join(transcripts.stamp(each * 1000) for each in missing),
        first=transcripts.stamp(snapshot.lines[0].start_ms),
        last=transcripts.stamp(snapshot.lines[-1].start_ms),
    )


def _note_head(brief: NoteBriefDto, context: AgentContext) -> str:
    date = f" ({brief.created_at[:10]})" if brief.created_at else ""
    label = context.references.named(context.references.notes.label_of(brief.note_id), brief.title)
    return f"### [{label}] {brief.title}{date}"


def summarize_hop(args: Mapping[str, Any]) -> str:
    """출발 시각을 말합니다. 시제는 안 씁니다. 어느 회의인지는 칩이 말합니다."""
    at = to_one_line(args.get("at"))
    return (
        f"{card_text('code/chat/card/transcript-hop', '연관 스크립트 읽기')} · {at}"
        if at
        else card_text("code/chat/card/transcript-hop", "연관 스크립트 읽기")
    )


def target_hop(args: Mapping[str, Any], references: ChatReferences) -> ToolTarget | None:
    note_id = references.notes.item_at(args.get("note"))
    return ToolTarget(kind="note", id=note_id) if note_id else None


def summarize_search(args: Mapping[str, Any]) -> str:
    """★ **시제를 안 씁니다.** 이 한 줄은 도는 동안과 끝난 뒤 **양쪽에서** 그대로 서 있습니다
    (`tool_call_result` 는 조회 결과 본문을 안 싣습니다). 「…하는 중」이면 체크 표시가 붙은
    완료된 줄에 「검색 중」이 남습니다. 도는지 끝났는지는 web 의 빛과 점이 말합니다."""
    asked = to_queries(args.get("queries"))
    return (
        f'{card_text("code/chat/card/transcript-search", "스크립트 검색")} · "{" / ".join(asked)}"'
        if asked
        else card_text("code/chat/card/transcript-search", "스크립트 검색")
    )


def target_search(args: Mapping[str, Any], references: ChatReferences) -> ToolTarget | None:
    asked = to_queries(args.get("queries"))
    return ToolTarget(kind="query", title=to_one_line(asked[0])) if asked else None


def tool_specs(limits: RenderingLimits) -> tuple[ToolSpec, ...]:
    def build(deps: ToolDeps) -> BaseTool:
        return build_transcripts_search(deps, limits)

    def build_hop(deps: ToolDeps) -> BaseTool:
        return build_transcript_hop(deps.search, limits)

    return (
        ToolSpec(
            name="transcripts.search",
            bundle="transcripts.search",
            kind="read",
            credential=None,
            build=build,
            max_chars=limits.tool_result_chars,
            summarize=summarize_search,
            target=target_search,
        ),
        ToolSpec(
            name="transcript.hop",
            bundle="transcript.hop",
            kind="read",
            credential=None,
            build=build_hop,
            max_chars=limits.tool_result_chars,
            summarize=summarize_hop,
            target=target_hop,
        ),
    )
