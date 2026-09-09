import httpx
from pydantic import BaseModel

from heymoa.application.dto.knowledge_summary import KnowledgeSummary
from heymoa.application.dto.project_knowledge import (
    KnowledgeEntries,
    KnowledgeItem,
    KnowledgeItemRead,
    KnowledgeItems,
    KnowledgeItemsRead,
    KnowledgePage,
    KnowledgeReader,
    KnowledgeReadError,
    KnowledgeRelation,
)
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.infrastructure.server import INTERNAL_TOKEN_HEADER
from heymoa.infrastructure.server.schemas.knowledge_summary import KnowledgeSummaryBody
from heymoa.infrastructure.server.schemas.project_knowledge import (
    KnowledgeItemBody,
    KnowledgeItemsBody,
    KnowledgePageBody,
    KnowledgeResponseBody,
)


class HttpProjectKnowledge:
    def __init__(self, client: httpx.AsyncClient, token: str) -> None:
        self._client = client
        self._token = token

    async def read_items(
        self, reader: KnowledgeReader, query: KnowledgeItemsRead
    ) -> KnowledgeItems:
        params = _params(reader, query.approval_version)
        params.update(_page_params(query.page, "limit", "afterItemId"))
        body = await self._get(query.project_id, "items", params, KnowledgeItemsBody)
        try:
            _require_version(body.approval_version, query.approval_version)
            values = tuple(item.to_value() for item in body.items)
            if any(not item.current for item in values):
                raise ValueError("현재 승인 목록에 과거 항목이 섞였습니다")
            page = _page(body, values, tuple(item.reference.id for item in values), query.page)
            return KnowledgeItems(body.approval_version, page)
        except ValueError as error:
            raise KnowledgeReadError("INVALID_RESPONSE") from error

    async def read_item(self, reader: KnowledgeReader, query: KnowledgeItemRead) -> KnowledgeItem:
        params = _params(reader, query.approval_version)
        params.update(_page_params(query.relations, "relationLimit", "afterRelationId"))
        params.update(_page_params(query.evidence, "evidenceLimit", "afterEvidenceId"))
        body = await self._get(
            query.project_id, f"items/{query.item_id}", params, KnowledgeItemBody
        )
        try:
            _require_version(body.approval_version, query.approval_version)
            item = body.item.to_value()
            if item.reference.id != query.item_id:
                raise ValueError("요청한 승인 항목과 응답이 다릅니다")
            relations = None
            if body.relations is not None:
                values = tuple(
                    KnowledgeRelation(x.to_value(), x.current) for x in body.relations.items
                )
                if any(
                    query.item_id not in (x.relation.source.id, x.relation.target.id)
                    for x in values
                ):
                    raise ValueError("직접 관계가 아닌 관계가 섞였습니다")
                relations = _page(
                    body.relations, values, tuple(x.relation.id for x in values), query.relations
                )
            evidence = None
            if body.evidence is not None:
                citations = tuple(x.to_value() for x in body.evidence.items)
                evidence = _page(
                    body.evidence, citations, tuple(x.id for x in citations), query.evidence
                )
            if (body.relations is None) != (query.relations is None) or (body.evidence is None) != (
                query.evidence is None
            ):
                raise ValueError("요청한 상세 페이지가 누락되거나 생략이 바뀌었습니다")
            return KnowledgeItem(body.approval_version, item, relations, evidence)
        except ValueError as error:
            raise KnowledgeReadError("INVALID_RESPONSE") from error

    async def read_summary(
        self,
        reader: KnowledgeReader,
        project_id: Tsid,
        approval_version: int | None = None,
    ) -> KnowledgeSummary:
        body = await self._get(
            project_id, "concept-summary", _params(reader, approval_version), KnowledgeSummaryBody
        )
        try:
            _require_version(body.approval_version, approval_version)
            summary = body.to_summary()
            if summary.project_id != project_id:
                raise ValueError("요청한 프로젝트와 요약 소속이 다릅니다")
            return summary
        except ValueError as error:
            raise KnowledgeReadError("INVALID_RESPONSE") from error

    async def _get[B: BaseModel](
        self,
        project_id: Tsid,
        suffix: str,
        params: dict[str, str | int],
        body_type: type[B],
    ) -> B:
        try:
            response = await self._client.get(
                f"/internal/v1/projects/{project_id}/knowledge/{suffix}",
                params=params,
                headers={INTERNAL_TOKEN_HEADER: self._token},
                follow_redirects=False,
            )
            if response.status_code >= 500:
                raise KnowledgeReadError("UNAVAILABLE")
            if response.status_code in (401, 403):
                raise KnowledgeReadError("ACCESS_DENIED")
            if response.status_code != 200:
                raise KnowledgeReadError(_failure_code(response))
            envelope = KnowledgeResponseBody.model_validate_json(response.content)
            if not envelope.success or envelope.error is not None or envelope.data is None:
                raise KnowledgeReadError("INVALID_RESPONSE")
            return body_type.model_validate(envelope.data)
        except KnowledgeReadError:
            raise
        except httpx.RequestError as error:
            raise KnowledgeReadError("UNAVAILABLE") from error
        except ValueError as error:
            raise KnowledgeReadError("INVALID_RESPONSE") from error


def _params(reader: KnowledgeReader, version: int | None) -> dict[str, str | int]:
    result: dict[str, str | int] = {
        "workspaceId": str(reader.workspace_id),
        "requestedBy": str(reader.requested_by),
    }
    if version is not None:
        if version < 0:
            raise ValueError("승인 버전은 음수일 수 없습니다")
        result["approvalVersion"] = version
    return result


def _page_params(page: KnowledgePage | None, limit: str, after: str) -> dict[str, str | int]:
    result: dict[str, str | int] = {limit: page.limit if page else 0}
    if page is not None and page.after is not None:
        result[after] = str(page.after)
    return result


def _require_version(actual: int, expected: int | None) -> None:
    if expected is not None and actual != expected:
        raise KnowledgeReadError("CONFLICT")


def _page[T, B](
    body: KnowledgePageBody[B],
    values: tuple[T, ...],
    ids: tuple[Tsid, ...],
    query: KnowledgePage | None,
) -> KnowledgeEntries[T]:
    ordered = tuple(str(x) for x in ids)
    if query is None or len(ids) > query.limit or ordered != tuple(sorted(set(ordered))):
        raise ValueError("페이지의 크기·순서·중복이 올바르지 않습니다")
    if query.after is not None and any(str(x) <= str(query.after) for x in ids):
        raise ValueError("페이지가 이전 위치로 되돌아갔습니다")
    expected = str(ids[-1]) if body.has_more and ids else None
    if (body.has_more and not ids) or body.next_after_id != expected:
        raise ValueError("이어 읽기 위치가 마지막 실제 항목과 다릅니다")
    return KnowledgeEntries(values, body.has_more, parse_tsid(expected) if expected else None)


def _failure_code(response: httpx.Response) -> str:
    payload = response.json()
    if (
        not isinstance(payload, dict)
        or payload.get("success") is not False
        or payload.get("data") is not None
    ):
        return "INVALID_RESPONSE"
    error = payload.get("error")
    code = error.get("code") if isinstance(error, dict) else None
    if not isinstance(code, str):
        return "INVALID_RESPONSE"
    return {
        (409, "PROJECT_KNOWLEDGE_CONFLICT"): "CONFLICT",
        (404, "NOT_FOUND"): "NOT_FOUND",
    }.get((response.status_code, code), "INVALID_RESPONSE")
