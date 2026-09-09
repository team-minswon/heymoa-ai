from heymoa.application.dto.action_context import ActionContext, ActionContextQuery
from heymoa.application.dto.project_knowledge import KnowledgeReadError, KnowledgeReadFailure
from heymoa.application.interfaces.action_context import ActionContextReader


class ReadActionContext:
    def __init__(self, reader: ActionContextReader) -> None:
        self._reader = reader

    async def read(self, query: ActionContextQuery) -> ActionContext:
        context = await self._reader.read(query)
        if (context.project_id, context.note_id, context.item.reference) != (
            query.project_id,
            query.note_id,
            query.target,
        ):
            raise KnowledgeReadError(KnowledgeReadFailure.CONFLICT)
        if (
            len(context.utterances) > query.max_segments
            or len(context.history or ()) > query.max_history
            or context.characters > query.max_characters
        ):
            raise KnowledgeReadError(KnowledgeReadFailure.INPUT_TOO_LARGE)
        return context
