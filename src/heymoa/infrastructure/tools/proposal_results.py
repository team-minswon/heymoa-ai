"""검색 순위의 명제 판만 원본에서 읽고 발견 결과로 옮깁니다."""

from collections.abc import Mapping
from itertools import groupby

from heymoa.application.dto.notes import NoteProposalDto, WorkspaceNotesDto
from heymoa.application.interfaces.proposal_search import FoundProposalDto
from heymoa.infrastructure.rendering import proposals
from heymoa.infrastructure.server.agent_api import AgentApi, AgentApiError
from heymoa.infrastructure.server.schemas.proposal_candidates import ProposalCandidatesBody
from heymoa.infrastructure.tools.result import ToolResult, failed_with, succeeded_with
from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["render_found"]


async def render_found(
    context: AgentContext,
    api: AgentApi,
    allowed: WorkspaceNotesDto,
    found: list[FoundProposalDto],
    limit: int,
    chars: int,
    partial: str,
    phrases: Mapping[str, str],
) -> tuple[str, ToolResult]:
    selected, notices, failed = await _select(context, api, found, limit)
    notice = " ".join(
        part
        for part in [
            partial,
            *notices,
            f"정렬 후보 풀 {len(found)}개에서 현재 원본 {len(selected)}개를 반환했습니다.",
            "이번 검색 후보만 확인했으며 후보 묶음의 끝은 전체 검색의 끝이 아닙니다.",
        ]
        if part
    )
    if not selected and failed:
        return failed_with(notice)
    ordered = [each for each in found if each in selected]
    groups = [
        (note, [selected[each] for each in items])
        for note, items in groupby(ordered, key=lambda each: each.note_id)
    ]
    titles = {brief.note_id: brief.title for brief in allowed.notes}
    context.read_notes.update({note: titles.get(note, "") for note, _ in groups})
    text = proposals.found_proposals(groups, titles, context.references, chars, phrases)
    return succeeded_with(text, found=len(ordered), notice=notice)


async def _select(
    context: AgentContext, api: AgentApi, found: list[FoundProposalDto], limit: int
) -> tuple[dict[FoundProposalDto, NoteProposalDto], list[str], bool]:
    """남은 응답 수와 실패 회의가 다음 후보 범위를 바꾸므로, 같은 반복에서 순위를 전진시킵니다."""
    selected: dict[FoundProposalDto, NoteProposalDto] = {}
    notices: list[str] = []
    failed = False
    blocked: set[str] = set()
    position = 0
    single_note = len({each.note_id for each in found}) == 1
    while position < len(found) and len(selected) < limit:
        end = len(found) if single_note else position + limit - len(selected)
        by_note: dict[str, list[FoundProposalDto]] = {}
        for each in found[position:end]:
            if each.note_id not in blocked:
                by_note.setdefault(each.note_id, []).append(each)
        position = end
        for note_id, candidates in by_note.items():
            label = context.references.notes.label_of(note_id)
            try:
                page = await _read_candidates(
                    context, api, note_id, candidates, min(len(candidates), limit - len(selected))
                )
            except (AgentApiError, ValueError):
                notices.append(f"{label} 회의의 원본 후보는 읽지 못해 확인하지 못했습니다.")
                blocked.add(note_id)
                failed = True
                continue
            matches = {
                FoundProposalDto(note_id, each.proposal_id, each.revision): NoteProposalDto(
                    each.proposal_id, (each.to_revision(),)
                )
                for each in page.proposals
            }
            selected.update({each: matches[each] for each in candidates if each in matches})
            notices.append(
                _page_notice(
                    label, page, len(candidates) - sum(each in matches for each in candidates)
                )
            )
            if not page.batch_exhausted:
                blocked.add(note_id)
    return selected, notices, failed


def _page_notice(label: str, page: ProposalCandidatesBody, dropped: int) -> str:
    if not page.batch_exhausted:
        return (
            f"{label} 후보 묶음은 일부만 확인했습니다. "
            f"검사 경계={page.examined_through_candidate_index}, "
            f"다음 후보 위치={page.next_candidate_index}."
        )
    return (
        f"{label}의 색인 후보 {dropped}개는 현재 원본 조건에 맞지 않아 제외했습니다."
        if dropped
        else ""
    )


async def _read_candidates(
    context: AgentContext,
    api: AgentApi,
    note_id: str,
    candidates: list[FoundProposalDto],
    limit: int,
) -> ProposalCandidatesBody:
    data = await context.read(
        api.read(
            "/internal/v2/notes/{note_id}/query/proposal-candidates",
            context.turn,
            {"note_id": note_id},
            candidateIds=",".join(each.proposal_id for each in candidates),
            candidateRevisions=",".join(str(each.revision) for each in candidates),
            currentOnly=True,
            limit=limit,
        )
    )
    page = ProposalCandidatesBody.model_validate(data)
    next_index = page.next_candidate_index
    if (
        len(page.proposals) > limit
        or page.examined_through_candidate_index > len(candidates)
        or (page.batch_exhausted and page.examined_through_candidate_index != len(candidates))
        or (next_index is not None and not 0 < next_index < page.examined_through_candidate_index)
    ):
        raise ValueError("후보 검사 위치가 요청한 후보 범위와 다릅니다")
    return page
