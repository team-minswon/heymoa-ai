"""회의 하나(또는 그 구간)의 대기 칸을 지금 다시 들게 당깁니다.

재처리는 실시간 lane 의 폴링이 합니다. 이 명령은 대기 칸의 다음 확인 시각(`next_attempt_at`)만
지금으로 당기고, 다음 tick 이 평소 경로로 그 구간을 다시 읽어 처리합니다. 당기는 규칙은 회의 종료 때
lane 이 부르는 것과 같은 저장소 메서드(`pull_waiting`)입니다.

lane 이 서 있으면(`BLOCKED_*`·`STOPPED_*`) 폴링이 그 회의를 안 봅니다. 당긴 뒤 그 사실을 알리고
실패로 끝납니다.

DB 는 앱과 같은 설정(`DatabaseSettings`, `.env` 의 `DATABASE_URL`)으로 붙습니다.

실행:
  uv run python scripts/live_reprocess.py --note 0K9GVJT2C4Q1Z
  uv run python scripts/live_reprocess.py --note 0K9GVJT2C4Q1Z --from 10 --to 20
"""

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from datetime import UTC, datetime

from heymoa.application.dto.live.dispatch import AttemptDto, LiveProgressDto
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.domain.value_objects.live_dispatch import LaneStatus
from heymoa.infrastructure.config.settings import DatabaseSettings
from heymoa.infrastructure.observability.database import OtelTransactionMetrics
from heymoa.infrastructure.persistence.database.engine import create_engine
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.live.live_progress_dao import LiveProgressDao


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="회의의 대기 칸을 지금 다시 들게 당깁니다")
    parser.add_argument("--note", required=True, type=_note, help="note 의 TSID")
    parser.add_argument("--from", dest="start", type=int, help="구간 시작 sequence")
    parser.add_argument("--to", dest="end", type=int, help="구간 끝 sequence")
    args = parser.parse_args(argv)
    if (args.start is None) != (args.end is None):
        parser.error("--from 과 --to 는 같이 줍니다")

    span = None if args.start is None else (args.start, args.end)
    pulled, progress = asyncio.run(_pull(args.note, span))
    for attempt in pulled:
        print(
            json.dumps(
                {
                    "run_key": str(attempt.run_key),
                    "from_sequence": attempt.from_sequence,
                    "to_sequence": attempt.to_sequence,
                },
                ensure_ascii=False,
            )
        )
    if not pulled:
        print(f"note {args.note} 에 당길 대기 칸이 없습니다", file=sys.stderr)
        return 1
    if progress is None or progress.lane_status is not LaneStatus.ACTIVE:
        lane = None if progress is None else progress.lane_status
        print(f"lane 이 {lane} 라 폴링이 이 회의를 보지 않습니다", file=sys.stderr)
        return 1
    return 0


async def _pull(
    note_id: Tsid, span: tuple[int, int] | None
) -> tuple[tuple[AttemptDto, ...], LiveProgressDto | None]:
    database = TransactionRunner(create_engine(DatabaseSettings().url), OtelTransactionMetrics())
    try:
        repository = LiveProgressDao(database)
        pulled = await repository.update_waiting_attempts_due(note_id, datetime.now(UTC), span)
        return pulled, await repository.find_by_note_id(note_id)
    finally:
        database.engine.dispose()


def _note(value: str) -> Tsid:
    try:
        return parse_tsid(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"TSID 가 아닙니다: {value}") from error


if __name__ == "__main__":
    sys.exit(main())
