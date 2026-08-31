"""옛 임베딩 표에 남은 chunk 를 표준 단위로 따라잡습니다.

**마이그레이션의 복사만으로는 부족합니다.** `deploy.sh` 는 마이그레이션을 컨테이너 교체
보다 먼저 돌리므로, 복사가 끝난 뒤에도 기존 컨테이너가 교체될 때까지 `transcript_embeddings`
에 계속 씁니다. 그 행들은 새 표에 영영 안 오고 그 회의가 채팅 검색에서 빕니다.

옛 표가 이 릴리스에서 살아 있으므로 기동 시점에 한 번 델타를 옮기면 교체 창이 아무리
길어도 간극이 닫힙니다 (`persistence.md`: 파생 색인 파이프라인은 재실행 가능해야 합니다).

**되돌리는 조건:** 옛 표를 지우는 후속 마이그레이션이 올라가면 이 파일과 부르는 자리를
같이 지웁니다. 그때까지는 기동마다 도는 무해한 no-op 입니다.
"""

import logging

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

__all__ = ["copy_legacy_chunks"]

logger = logging.getLogger(__name__)

_LEGACY_TABLE = text("SELECT to_regclass('public.transcript_embeddings') IS NOT NULL")

_COPY = text(
    """
    WITH stale AS (
        SELECT legacy.note_id
        FROM transcript_embeddings AS legacy
        GROUP BY legacy.note_id
        HAVING MAX(legacy.created_at) > COALESCE(
            (SELECT MAX(unit.created_at) FROM transcript_units AS unit
             WHERE unit.note_id = legacy.note_id AND unit.kind = 'CHUNK'),
            '-infinity'::timestamptz
        )
    ),
    cleared AS (
        DELETE FROM transcript_units AS unit
        USING stale
        WHERE unit.note_id = stale.note_id AND unit.kind = 'CHUNK'
        RETURNING 1
    )
    INSERT INTO transcript_units (note_id, kind, text, embedding, metadata)
    SELECT legacy.note_id, 'CHUNK', legacy.text, legacy.embedding,
           jsonb_build_object('chunk_index', legacy.chunk_index, 'start_ms', legacy.start_ms,
                              'legacy', true)
    FROM transcript_embeddings AS legacy
    JOIN stale ON stale.note_id = legacy.note_id
    RETURNING 1
    """
)
"""옛 표가 **더 최근에 쓰인** 회의만 옮깁니다.

`created_at` 비교가 두 방향을 한 번에 가릅니다.

    옛 표가 더 최근   교체 창에 옛 앱이 다시 색인했다. 그 회의를 통째로 갈아끼운다
    새 표가 더 최근   새 앱이 이미 다시 잘랐다. **건드리지 않는다** — 옛 표는 교체 뒤
                     얼어 있으므로, 그것을 최신으로 보면 새 결과를 덮는다

그래서 기동마다 돌려도 결과가 같습니다. 옛 앱이 회의 하나를 지우고 다시 넣는 식으로
쓰므로 판정도 회의 단위입니다.
"""


_DROP_ORPHANS = text(
    """
    DELETE FROM transcript_units AS unit
    WHERE unit.kind = 'CHUNK' AND unit.metadata ? 'legacy'
      AND NOT EXISTS (
          SELECT 1 FROM transcript_embeddings AS legacy WHERE legacy.note_id = unit.note_id
      )
    RETURNING 1
    """
)
"""옛 앱이 **지운** 회의의 복사본을 걷어냅니다.

위 델타는 옛 표를 출발점으로 삼아서, 옛 앱이 빈 전사로 다시 색인해 legacy 행이 통째로
사라진 회의를 아예 못 봅니다. 그 회의는 새 표에 옛 본문만 남습니다.

**표식으로 가릅니다.** 복사한 행에만 `metadata.legacy` 가 붙으므로 새 앱이 자른 조각은
안 건드립니다 — 새 노트는 옛 표에 아예 없어서, 표식 없이 지우면 그 회의의 검색이
기동마다 사라집니다.
"""


async def copy_legacy_chunks(session_factory: async_sessionmaker[AsyncSession]) -> int:
    """옮기거나 걷어낸 행 수를 돌려줍니다. 옛 표가 없으면 0 입니다."""
    async with session_factory() as session, session.begin():
        if not await session.scalar(_LEGACY_TABLE):
            return 0
        copied = len((await session.execute(_COPY)).all())
        dropped = len((await session.execute(_DROP_ORPHANS)).all())
    if copied or dropped:
        logger.info(
            "옛 임베딩 표의 조각을 표준 단위에 맞췄습니다: copied=%d dropped=%d", copied, dropped
        )
    return copied + dropped
