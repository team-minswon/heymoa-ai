import httpx

from heymoa.application.dto.action_context import ActionContext, ActionContextQuery
from heymoa.application.dto.project_knowledge import KnowledgeReadError, KnowledgeReadFailure
from heymoa.infrastructure.server import INTERNAL_TOKEN_HEADER
from heymoa.infrastructure.server.schemas.action_context import ActionContextBody
from heymoa.infrastructure.server.schemas.project_knowledge import KnowledgeResponseBody


class HttpActionContextReader:
    def __init__(self, client: httpx.AsyncClient, token: str) -> None:
        self._client = client
        self._token = token

    async def read(self, query: ActionContextQuery) -> ActionContext:
        try:
            response = await self._client.get(
                f"/internal/v1/notes/{query.note_id}/review-items/{query.target.id}/action-context",
                params={
                    "requestedBy": str(query.reader.requested_by),
                    "workspaceId": str(query.reader.workspace_id),
                    "projectId": str(query.project_id),
                    "revision": query.target.revision,
                    "surroundingSegments": query.surrounding_segments,
                    "maxSegments": query.max_segments,
                    "maxCharacters": query.max_characters,
                },
                headers={INTERNAL_TOKEN_HEADER: self._token},
                follow_redirects=False,
            )
            return _read(response)
        except httpx.RequestError as error:
            raise KnowledgeReadError(KnowledgeReadFailure.UNAVAILABLE) from error
        except ValueError as error:
            raise KnowledgeReadError(KnowledgeReadFailure.INVALID_RESPONSE) from error


def _read(response: httpx.Response) -> ActionContext:
    if response.status_code >= 500:
        raise KnowledgeReadError(KnowledgeReadFailure.UNAVAILABLE)
    if response.status_code in (401, 403):
        raise KnowledgeReadError(KnowledgeReadFailure.ACCESS_DENIED)
    envelope = KnowledgeResponseBody.model_validate_json(response.content)
    if response.status_code != 200:
        if envelope.success or envelope.data is not None or envelope.error is None:
            raise KnowledgeReadError(KnowledgeReadFailure.INVALID_RESPONSE)
        code = envelope.error.get("code")
        known = {
            (409, "ACTION_CONTEXT_CONFLICT"): KnowledgeReadFailure.CONFLICT,
            (422, "ACTION_CONTEXT_LIMIT_EXCEEDED"): KnowledgeReadFailure.INPUT_TOO_LARGE,
            (404, "NOT_FOUND"): KnowledgeReadFailure.NOT_FOUND,
            (404, "PROJECT_NOT_FOUND"): KnowledgeReadFailure.NOT_FOUND,
            (404, "NOTE_NOT_FOUND"): KnowledgeReadFailure.NOT_FOUND,
            (404, "MEETING_REVIEW_NOT_FOUND"): KnowledgeReadFailure.NOT_FOUND,
        }
        raise KnowledgeReadError(
            known.get((response.status_code, str(code)), KnowledgeReadFailure.INVALID_RESPONSE)
        )
    if not envelope.success or envelope.error is not None or envelope.data is None:
        raise KnowledgeReadError(KnowledgeReadFailure.INVALID_RESPONSE)
    return ActionContextBody.model_validate(envelope.data).to_value()
