"""안건·지식 검색의 저장소 장애가 port 가 약속한 `SearchUnavailableError` 로 좁혀지는지 봅니다.

좁혀지지 않으면 외부 에이전트 검색 경로가 424 대신 500 을 내고, Service Connect 가 그 태스크를
빼서 같은 태스크의 채팅·실시간·분석까지 빠집니다. 전사·명제 검색은 `test_transcript_search.py` 가 봅니다.
"""

import pytest

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.storage import StorageTimeoutError
from heymoa.domain.exceptions import SearchUnavailableError
from heymoa.domain.value_objects.search import NoteScopeVo
from heymoa.infrastructure.persistence.agendas.agenda_index_dao import AgendaIndexDao
from heymoa.infrastructure.persistence.search.project_knowledge_dao import ProjectKnowledgeDao
from tests.unit.infrastructure.persistence.test_transcript_search import (
    _Embeddings,
    _FailingDatabase,
)

TIMED_OUT = _FailingDatabase(StorageTimeoutError("질의가 시간을 넘겼습니다"))


async def test_안건_색인이_시간을_넘기면_검색_실패로_좁힌다() -> None:
    agendas = AgendaIndexDao(TIMED_OUT, _Embeddings())  # type: ignore[arg-type]

    with pytest.raises(SearchUnavailableError):
        await agendas.find_similar(NoteScopeVo(("0K9GVJT2C4N1A",)), "예산", 5)


async def test_지식_색인이_시간을_넘기면_검색_실패로_좁힌다() -> None:
    knowledge = ProjectKnowledgeDao(TIMED_OUT, _Embeddings(), embedding_batch=8)  # type: ignore[arg-type]

    with pytest.raises(SearchUnavailableError):
        await knowledge.find_scores(parse_tsid("0K9GVJT2C4P1A"), ("결제",))
