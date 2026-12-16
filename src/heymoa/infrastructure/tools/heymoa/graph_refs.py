"""그래프의 출발 번호와 판정 당시 끝점 참조를 연결합니다."""

import json
import re
from collections.abc import Mapping
from typing import Any

from pydantic import ValidationError

from heymoa.application.services.chat.chat_references import (
    ChatReferences,
    KnowledgeHandle,
    ProposalHandle,
)
from heymoa.infrastructure.server.agent_api import AgentApiError, AgentApiFailure
from heymoa.infrastructure.server.schemas.knowledge.graph_queries import (
    KnowledgeGraphQueryBody,
    ProposalGraphQueryBody,
)
from heymoa.infrastructure.tools.heymoa.args import TSID
from heymoa.infrastructure.tools.spec import to_one_line

__all__ = ["graph_selection", "graph_labels", "graph_metadata_fits"]


def graph_metadata_fits(data: Mapping[str, Any], max_chars: int) -> bool:
    metadata = {
        key: value
        for key, value in data.items()
        if key not in {"relations", "items", "proposals", "references"}
    }
    return len(json.dumps(metadata, ensure_ascii=False)) <= max_chars


def graph_selection(
    args: Mapping[str, Any], ids: dict[str, Any], params: dict[str, Any], references: ChatReferences
) -> bool:
    return (
        _knowledge_starts(args, ids, params, references)
        and _proposal_starts(args, ids, params, references)
        and ("items" not in args or "after_relation_id" not in args or "approvalVersion" in params)
    )


def _knowledge_starts(
    args: Mapping[str, Any],
    ids: Mapping[str, str],
    params: dict[str, Any],
    references: ChatReferences,
) -> bool:
    for name, key in (("items", "itemIds"), ("target_items", "targetItemIds")):
        if name not in args:
            continue
        values = []
        for given in args[name]:
            handle = references.items.item_at(given)
            if handle is not None:
                if (
                    handle.project_id != ids.get("project_id")
                    or params.get("approvalVersion", handle.approval_version)
                    != handle.approval_version
                ):
                    return False
                params["approvalVersion"] = handle.approval_version
                values.append(str(handle.reference.id))
            elif re.fullmatch(TSID, given):
                values.append(given)
            else:
                return False
        params[key] = values
    return True


def _proposal_starts(
    args: Mapping[str, Any],
    ids: Mapping[str, str],
    params: dict[str, Any],
    references: ChatReferences,
) -> bool:
    for name, key in (("proposals", "proposalIds"), ("target_proposals", "targetProposalIds")):
        if name not in args:
            continue
        values = []
        for given in args[name]:
            proposal = references.proposals.item_at(given)
            if proposal is not None:
                if proposal.note_id != ids.get("note_id"):
                    return False
                values.append(proposal.proposal_id)
            elif re.fullmatch(TSID, given):
                values.append(given)
            else:
                return False
        params[key] = values
    return True


def graph_labels(data: Any, ids: Mapping[str, str], references: ChatReferences) -> dict[str, Any]:
    try:
        labels = (
            _approved_labels(data, ids["project_id"], references)
            if "project_id" in ids
            else _proposal_labels(data, ids["note_id"], references)
        )
    except (ValidationError, KeyError, TypeError) as error:
        raise AgentApiError(AgentApiFailure.INVALID_RESPONSE) from error
    return {"references": labels, **data}


def _approved_labels(data: Any, project_id: str, references: ChatReferences) -> dict[str, Any]:
    labels = {}
    page = KnowledgeGraphQueryBody.model_validate(data)
    for item in page.items:
        handle = KnowledgeHandle(project_id, page.approval_version, item.reference.to_value())
        label = references.items.label_of(handle)
        references.named(label, to_one_line(item.content))
        labels[label] = item.reference.model_dump(by_alias=True)
    return labels


def _proposal_labels(data: Any, note_id: str, references: ChatReferences) -> dict[str, Any]:
    labels: dict[str, Any] = {}
    page = ProposalGraphQueryBody.model_validate(data)
    for proposal in page.proposals:
        label = references.proposals.label_of(ProposalHandle(note_id, proposal.proposal_id))
        references.named(label, to_one_line(proposal.content))
        selected = labels.setdefault(label, {"proposalId": proposal.proposal_id, "revisions": []})
        if proposal.revision not in selected["revisions"]:
            selected["revisions"].append(proposal.revision)
    return labels
