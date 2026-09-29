import logging
from datetime import UTC, datetime
from typing import Any

import pytest

from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.deleted_notes import NoteDeletion
from heymoa.application.services.note_deletion import NoteDeletedHandler

NOTE = "0K9GVJT2C4Q2A"
DELETED_AT = datetime(2026, 9, 29, 1, 0, 0, tzinfo=UTC)
NOW = datetime(2026, 9, 29, 1, 0, 3, 250000, tzinfo=UTC)


class FakeDeletedNotes:
    def __init__(self, rows: int = 5) -> None:
        self.purged: list[NoteDeletion] = []
        self.rows = rows

    async def purge(self, deletion: NoteDeletion) -> int:
        self.purged.append(deletion)
        return self.rows

    async def purge_if_deleted(self, note_id: Tsid) -> bool:
        raise AssertionError("소비자는 부르지 않습니다")


def _handler(notes: FakeDeletedNotes) -> NoteDeletedHandler:
    return NoteDeletedHandler(notes, clock=lambda: NOW)


async def test_노트와_요청_ID로_정리하고_INFO를_남깁니다(caplog: Any) -> None:
    notes = FakeDeletedNotes(rows=5)

    with caplog.at_level(logging.INFO):
        await _handler(notes)(
            {
                "noteId": NOTE,
                "deletedAt": "2026-09-29T01:00:00Z",
                "analysisRequestIds": ["0K9GVJT2C4Q2B"],
            }
        )

    assert notes.purged == [NoteDeletion(parse_tsid(NOTE), DELETED_AT, ("0K9GVJT2C4Q2B",))]
    [record] = [r for r in caplog.records if "삭제된 노트 정리 완료" in r.getMessage()]
    assert record.levelno == logging.INFO
    assert "rows=5" in record.getMessage()
    assert "lag_ms=3250" in record.getMessage()
    assert NOTE in record.getMessage()


async def test_목록이_잘렸으면_느린_길로_넘깁니다() -> None:
    notes = FakeDeletedNotes()

    await _handler(notes)(
        {
            "noteId": NOTE,
            "deletedAt": "2026-09-29T01:00:00.123456Z",
            "analysisRequestIds": [],
            "analysisRequestIdsTruncated": True,
        }
    )

    assert notes.purged[0].analysis_request_ids is None


@pytest.mark.parametrize(
    "payload",
    [
        {"deletedAt": "2026-09-29T01:00:00Z", "analysisRequestIds": []},
        {"noteId": "nope", "deletedAt": "2026-09-29T01:00:00Z", "analysisRequestIds": []},
        {"noteId": NOTE, "deletedAt": "yesterday", "analysisRequestIds": []},
        {"noteId": NOTE, "deletedAt": "2026-09-29T01:00:00Z", "analysisRequestIds": [1]},
    ],
)
async def test_모양이_틀린_페이로드는_던져서_메시지를_남깁니다(payload: dict[str, Any]) -> None:
    notes = FakeDeletedNotes()

    with pytest.raises(ValueError):
        await _handler(notes)(payload)

    assert notes.purged == []
