"""회의 하나(또는 그 구간)의 대기 칸을 지금 다시 들게 당깁니다.

재처리는 실시간 lane 의 폴링이 합니다. 이 명령은 대기 칸의 다음 확인 시각(`next_attempt_at`)만
지금으로 당기고, 다음 tick 이 평소 경로로 그 구간을 다시 읽어 처리합니다. 뒤의 처리로 덮여 이미
닫힌 구간(`next_attempt_at` 이 빈 것)은 건드리지 않습니다.

lane 이 서 있으면(`BLOCKED_*`·`STOPPED_*`) 폴링이 그 회의를 안 봅니다. 당긴 뒤 그 사실을 알리고
실패로 끝납니다.

DB 는 앱과 같은 설정(`DatabaseSettings`, `.env` 의 `DATABASE_URL`)으로 붙습니다.

실행:
  uv run python scripts/live_reprocess.py --note 0K9GVJT2C4Q1Z
  uv run python scripts/live_reprocess.py --note 0K9GVJT2C4Q1Z --from 10 --to 20
"""

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import Connection, Row, create_engine, text

from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.infrastructure.config.settings import DatabaseSettings

# 대기 칸은 `ix_live_context_attempts_waiting` 의 조건 그대로입니다.
_PULL = text(
    "UPDATE live_context_attempts SET next_attempt_at = :at"
    " WHERE note_id = :note_id AND status = 'FAILED' AND next_attempt_at IS NOT NULL"
    " AND from_sequence <= COALESCE(CAST(:to_sequence AS integer), to_sequence)"
    " AND to_sequence >= COALESCE(CAST(:from_sequence AS integer), from_sequence)"
    " RETURNING run_key, from_sequence, to_sequence"
)
_LANE = text("SELECT lane_status FROM live_context_progress WHERE note_id = :note_id")


def pull_waiting(
    connection: Connection, note_id: Tsid, span: tuple[int, int] | None, *, at: datetime
) -> list[Row[tuple[str, int, int]]]:
    """대기 칸 가운데 `span` 과 겹치는 것의 다음 확인 시각을 `at` 으로 당깁니다. 당긴 행을 구간 순으로 돌려줍니다."""
    start, end = span if span is not None else (None, None)
    rows = connection.execute(
        _PULL, {"at": at, "note_id": str(note_id), "from_sequence": start, "to_sequence": end}
    ).all()
    return sorted(rows, key=lambda row: row.from_sequence)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="회의의 대기 칸을 지금 다시 들게 당깁니다")
    parser.add_argument("--note", required=True, type=_note, help="note 의 TSID")
    parser.add_argument("--from", dest="start", type=int, help="구간 시작 sequence")
    parser.add_argument("--to", dest="end", type=int, help="구간 끝 sequence")
    args = parser.parse_args(argv)
    if (args.start is None) != (args.end is None):
        parser.error("--from 과 --to 는 같이 줍니다")

    span = None if args.start is None else (args.start, args.end)
    engine = create_engine(DatabaseSettings().url)
    with engine.begin() as connection:
        pulled = pull_waiting(connection, args.note, span, at=datetime.now(UTC))
        lane = connection.execute(_LANE, {"note_id": str(args.note)}).scalar_one_or_none()
    engine.dispose()
    for row in pulled:
        print(json.dumps(row._asdict(), ensure_ascii=False))
    if not pulled:
        print(f"note {args.note} 에 당길 대기 칸이 없습니다", file=sys.stderr)
        return 1
    if lane != "ACTIVE":
        print(f"lane 이 {lane} 라 폴링이 이 회의를 보지 않습니다", file=sys.stderr)
        return 1
    return 0


def _note(value: str) -> Tsid:
    try:
        return parse_tsid(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"TSID 가 아닙니다: {value}") from error


if __name__ == "__main__":
    sys.exit(main())
