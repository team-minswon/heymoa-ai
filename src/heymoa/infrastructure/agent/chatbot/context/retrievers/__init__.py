"""무엇을 근거로 삼나. **리트리버 하나 = 모듈 하나입니다.**

profile이 `context:` 한 줄로 고릅니다. 새 근거 방식은 모듈 하나와 아래 표의 한 줄이고,
오케스트레이터도 runner도 안 엽니다.

컨텍스트 블록과 "검색에서 이 노트를 뺄지"를 **같은 리트리버가 답합니다.** 갈라 두면
근거 방식을 더할 때 한쪽을 빠뜨립니다.
"""

from collections.abc import Mapping

from heymoa.application.policies.chat import ContextKind
from heymoa.infrastructure.agent.chatbot.context.retrievers import note_index, whole_note
from heymoa.infrastructure.agent.chatbot.context.retrievers.base import Retriever

__all__ = ["RETRIEVERS", "Retriever", "for_kind"]

RETRIEVERS: Mapping[ContextKind, Retriever] = {
    ContextKind.WHOLE_NOTE: whole_note.WholeNote(),
    ContextKind.NOTE_INDEX: note_index.NoteIndex(),
}


def for_kind(kind: ContextKind) -> Retriever:
    return RETRIEVERS[kind]
