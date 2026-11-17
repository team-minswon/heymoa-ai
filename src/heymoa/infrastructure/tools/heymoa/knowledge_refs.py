"""승인 항목의 대화 번호와 원본 선택판을 연결합니다."""

import re
from collections.abc import Mapping
from typing import Any

from pydantic import ValidationError

from heymoa.application.services.chat.chat_references import ChatReferences, KnowledgeHandle
from heymoa.infrastructure.server.agent_api import AgentApiError, AgentApiFailure
from heymoa.infrastructure.server.schemas.knowledge.project_knowledge import KnowledgeReferenceBody
from heymoa.infrastructure.server.schemas.knowledge.queries import (
    KnowledgeQueryItemsBody,
    KnowledgeQuerySourceBody,
)
from heymoa.infrastructure.tools.heymoa.args import TSID
from heymoa.infrastructure.tools.spec import to_one_line

__all__ = ["knowledge_selection", "knowledge_labels"]


def knowledge_selection(
    args: Mapping[str, Any], ids: dict[str, Any], params: dict[str, Any], references: ChatReferences
) -> bool:
    given = args.get("item")
    if given is None:
        return True
    handle = references.items.item_at(given)
    if handle is None:
        if not re.fullmatch(TSID, given):
            return False
        ids["item_id"] = given
    else:
        if ids.get("project_id") != handle.project_id:
            return False
        ids["item_id"] = str(handle.reference.id)
        for key, value in (
            ("approvalVersion", handle.approval_version),
            ("revision", handle.reference.revision),
        ):
            if key in params and params[key] != value:
                return False
            params[key] = value
    return not any(
        name in args for name in ("after_relation_id", "after_evidence_id", "after_source_item_id")
    ) or all(key in params for key in ("approvalVersion", "revision"))


def knowledge_labels(
    data: Any, project_id: str, references: ChatReferences, item_id: str | None
) -> dict[str, Any]:
    labels = {}
    try:
        schema = KnowledgeQuerySourceBody if item_id is not None else KnowledgeQueryItemsBody
        version = schema.model_validate(data).approval_version
        rows = [data["item"]] if "item" in data else data["items"]
        for item in rows:
            reference = KnowledgeReferenceBody.model_validate(item["reference"]).to_value()
            handle = KnowledgeHandle(project_id, version, reference)
            label = references.items.label_of(handle)
            references.named(label, to_one_line(item.get("content")))
            labels[label] = item["reference"]
    except (ValidationError, KeyError, TypeError) as error:
        raise AgentApiError(AgentApiFailure.INVALID_RESPONSE) from error
    return {"references": labels, **data}
