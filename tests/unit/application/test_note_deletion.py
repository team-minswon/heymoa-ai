import logging
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.deletion.deleted_notes import NoteDeletionDto
from heymoa.application.services.note_deletion import DeletedNoteSweepService, NoteDeletedHandler
from heymoa.infrastructure.workers.queue_events import parse_note_deleted, subscribe

NOTE = "0K9GVJT2C4Q2A"
DELETED_AT = datetime(2026, 9, 29, 1, 0, 0, tzinfo=UTC)
NOW = datetime(2026, 9, 29, 1, 0, 3, 250000, tzinfo=UTC)


class FakeDeletedNotes:
    def __init__(self, rows: int = 5) -> None:
        self.purged: list[NoteDeletionDto] = []
        self.rows = rows

    async def delete_by_note(self, deletion: NoteDeletionDto) -> int:
        self.purged.append(deletion)
        return self.rows

    async def delete_if_marked(self, note_id: Tsid) -> bool:
        raise AssertionError("소비자는 부르지 않습니다")

    async def delete_recently_marked(self, since: datetime) -> Mapping[Tsid, int]:
        self.since = since
        return self.swept

    swept: Mapping[Tsid, int] = {}
    since: datetime | None = None


def _handler(notes: FakeDeletedNotes) -> Any:
    return subscribe(parse_note_deleted, NoteDeletedHandler(notes, clock=lambda: NOW))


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

    assert notes.purged == [NoteDeletionDto(parse_tsid(NOTE), DELETED_AT, ("0K9GVJT2C4Q2B",))]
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


async def test_안전망은_24시간_안_표식을_다시_지우고_정리한_회의만_INFO로_남깁니다(
    caplog: Any,
) -> None:
    notes = FakeDeletedNotes()
    notes.swept = {parse_tsid(NOTE): 3}

    with caplog.at_level(logging.INFO):
        await DeletedNoteSweepService(notes, clock=lambda: NOW).tick()

    assert notes.since == NOW - timedelta(hours=24)
    [record] = caplog.records
    assert "회의 삭제 후 남은 참조 데이터를 지웠습니다" in record.getMessage()
    assert f"note_id={NOTE} rows=3" in record.getMessage()


async def test_안전망이_지운_것이_없으면_조용합니다(caplog: Any) -> None:
    with caplog.at_level(logging.DEBUG):
        await DeletedNoteSweepService(FakeDeletedNotes(), clock=lambda: NOW).tick()

    assert caplog.records == []


@pytest.mark.parametrize("version", [0, 7])
async def test_프로젝트와_삭제_승인_판을_정리_저장소에_전달합니다(version: int) -> None:
    notes = FakeDeletedNotes()

    await _handler(notes)(
        {
            "noteId": NOTE,
            "deletedAt": "2026-09-29T01:00:00Z",
            "projectId": "0K9GVJT2C4Q3A",
            "projectApprovalVersion": version,
        }
    )

    assert notes.purged == [
        NoteDeletionDto(parse_tsid(NOTE), DELETED_AT, (), parse_tsid("0K9GVJT2C4Q3A"), version)
    ]


@pytest.mark.parametrize(
    "project",
    [
        {"projectId": "0K9GVJT2C4Q3A"},
        {"projectApprovalVersion": 7},
        {"projectId": "0K9GVJT2C4Q3A", "projectApprovalVersion": None},
        {"projectId": None, "projectApprovalVersion": 7},
        {"projectId": "invalid", "projectApprovalVersion": 7},
        {"projectId": 1, "projectApprovalVersion": 7},
        *[
            {"projectId": "0K9GVJT2C4Q3A", "projectApprovalVersion": version}
            for version in (-1, True, False, 1.5, "7")
        ],
    ],
)
async def test_틀린_프로젝트_삭제_판은_정리하지_않고_재전송하도록_실패합니다(
    project: dict[str, Any],
) -> None:
    notes = FakeDeletedNotes()

    with pytest.raises(ValueError):
        await _handler(notes)({"noteId": NOTE, "deletedAt": "2026-09-29T01:00:00Z", **project})

    assert notes.purged == []
