"""무엇을 근거로 삼나. **리트리버 하나 = 모듈 하나입니다.**

profile이 `context:` 한 줄로 고릅니다. 새 근거 방식을 더할 때 모듈 하나와 아래 표의
한 줄만 늘리고, 오케스트레이터도 runner도 안 엽니다.

전에는 `if kind is WHOLE_NOTE`가 **두 곳**에 있었습니다. 컨텍스트 블록을 만드는
자리와, 검색에서 그 노트를 뺄지 정하는 자리입니다. 둘이 같은 enum을 따로 보고 있어서
근거 방식을 하나 더하면 한쪽을 빠뜨리게 되어 있었습니다. 이제 둘 다 리트리버가 답합니다.

`agent-design.md`가 예고한 확장이 여기 옵니다 — 끝난 회의는 전사 전체가 아니라
요약만 넣고 본문을 도구로 넘기는 방식입니다. 모듈 하나와 아래 한 줄입니다.
"""

from collections.abc import Mapping

from heymoa.application.policies.chat import ContextKind
from heymoa.infrastructure.agent.context.retrievers import note_index, whole_note
from heymoa.infrastructure.agent.context.retrievers.base import Retriever

__all__ = ["RETRIEVERS", "Retriever", "for_kind"]

RETRIEVERS: Mapping[ContextKind, Retriever] = {
    ContextKind.WHOLE_NOTE: whole_note.WholeNote(),
    ContextKind.NOTE_INDEX: note_index.NoteIndex(),
}


def for_kind(kind: ContextKind) -> Retriever:
    return RETRIEVERS[kind]
