import httpx

from heymoa.application.dto.knowledge_summary import KnowledgeSummaryDto
from heymoa.application.dto.project_knowledge import (
    MAX_PAGE_SIZE,
    KnowledgeChangesDto,
    KnowledgeChangesReadDto,
    KnowledgeItemDto,
    KnowledgeItemReadDto,
    KnowledgeItemsDto,
    KnowledgeItemsReadDto,
    KnowledgeReaderDto,
    KnowledgeReadError,
    KnowledgeReadFailure,
    KnowledgeRelationDto,
)
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.policies.runtime import ServerReadRetryPolicy
from heymoa.infrastructure.server.knowledge_request import (
    get_knowledge,
    page_params,
    read_page,
    reader_params,
    require_version,
)
from heymoa.infrastructure.server.schemas.knowledge_summary import KnowledgeSummaryBody
from heymoa.infrastructure.server.schemas.project_knowledge import (
    KnowledgeChangesBody,
    KnowledgeItemBody,
    KnowledgeItemsBody,
)


class HttpProjectKnowledge:
    def __init__(
        self,
        client: httpx.AsyncClient,
        token: str,
        retry: ServerReadRetryPolicy | None = None,
    ) -> None:
        self._client = client
        self._token = token
        self._retry = retry

    async def read_items(
        self, reader: KnowledgeReaderDto, query: KnowledgeItemsReadDto
    ) -> KnowledgeItemsDto:
        params = reader_params(reader, query.approval_version)
        params.update(page_params(query.page, "limit", "afterItemId"))
        if query.kind is not None:
            params["kind"] = query.kind.value
        body = await get_knowledge(
            self._client,
            self._token,
            query.project_id,
            "items",
            params,
            KnowledgeItemsBody,
            self._retry,
        )
        try:
            require_version(body.approval_version, query.approval_version)
            values = tuple(item.to_value() for item in body.items)
            if any(not item.current for item in values):
                raise ValueError("현재 승인 목록에 과거 항목이 섞였습니다")
            page = read_page(body, values, tuple(item.reference.id for item in values), query.page)
            return KnowledgeItemsDto(body.approval_version, page)
        except ValueError as error:
            raise KnowledgeReadError(KnowledgeReadFailure.INVALID_RESPONSE) from error

    async def read_changes(
        self, reader: KnowledgeReaderDto, query: KnowledgeChangesReadDto
    ) -> KnowledgeChangesDto:
        params = reader_params(reader, None)
        params.update(since=query.since, limit=MAX_PAGE_SIZE)
        if query.cursor is not None:
            params["cursor"] = query.cursor
        body = await get_knowledge(
            self._client,
            self._token,
            query.project_id,
            "changes",
            params,
            KnowledgeChangesBody,
            self._retry,
        )
        try:
            if body.has_more != (body.next_cursor is not None):
                raise ValueError("이어 읽기 표시와 이어 읽을 자리가 어긋났습니다")
            ended = tuple(parse_tsid(item_id) for item_id in body.ended_item_ids)
            # 그 사이 바뀌었다가 끝난 항목은 끝난 쪽만 둡니다.
            items = tuple(
                value
                for value in (item.to_value() for item in body.items)
                if value.reference.id not in ended
            )
            return KnowledgeChangesDto(body.approval_version, items, ended, body.next_cursor)
        except ValueError as error:
            raise KnowledgeReadError(KnowledgeReadFailure.INVALID_RESPONSE) from error

    async def read_item(
        self, reader: KnowledgeReaderDto, query: KnowledgeItemReadDto
    ) -> KnowledgeItemDto:
        params = reader_params(reader, query.approval_version)
        params.update(page_params(query.relations, "relationLimit", "afterRelationId"))
        params.update(page_params(query.evidence, "evidenceLimit", "afterEvidenceId"))
        body = await get_knowledge(
            self._client,
            self._token,
            query.project_id,
            f"items/{query.item_id}",
            params,
            KnowledgeItemBody,
            self._retry,
        )
        try:
            require_version(body.approval_version, query.approval_version)
            item = body.item.to_value()
            if item.reference.id != query.item_id:
                raise ValueError("요청한 승인 항목과 응답이 다릅니다")
            relations = None
            if body.relations is not None:
                values = tuple(
                    KnowledgeRelationDto(x.to_value(), x.current) for x in body.relations.items
                )
                if any(
                    query.item_id not in (x.relation.source.id, x.relation.target.id)
                    for x in values
                ):
                    raise ValueError("직접 관계가 아닌 관계가 섞였습니다")
                relations = read_page(
                    body.relations, values, tuple(x.relation.id for x in values), query.relations
                )
            evidence = None
            if body.evidence is not None:
                citations = tuple(x.to_value() for x in body.evidence.items)
                evidence = read_page(
                    body.evidence, citations, tuple(x.id for x in citations), query.evidence
                )
            if (body.relations is None) != (query.relations is None) or (body.evidence is None) != (
                query.evidence is None
            ):
                raise ValueError("요청한 상세 페이지가 누락되거나 생략이 바뀌었습니다")
            return KnowledgeItemDto(body.approval_version, item, relations, evidence)
        except ValueError as error:
            raise KnowledgeReadError(KnowledgeReadFailure.INVALID_RESPONSE) from error

    async def read_summary(
        self,
        reader: KnowledgeReaderDto,
        project_id: Tsid,
        approval_version: int | None = None,
    ) -> KnowledgeSummaryDto:
        body = await get_knowledge(
            self._client,
            self._token,
            project_id,
            "concept-summary",
            reader_params(reader, approval_version),
            KnowledgeSummaryBody,
            self._retry,
        )
        try:
            require_version(body.approval_version, approval_version)
            summary = body.to_summary()
            if summary.project_id != project_id:
                raise ValueError("요청한 프로젝트와 요약 소속이 다릅니다")
            return summary
        except ValueError as error:
            raise KnowledgeReadError(KnowledgeReadFailure.INVALID_RESPONSE) from error
