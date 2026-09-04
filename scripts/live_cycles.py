"""회의 하나의 실시간 분류 주기를 시간순으로 되짚습니다.

시도 원장의 `record`(`CycleRecord`) 를 `run_key` 순으로 한 줄씩 JSONL 로 찍고, 마지막 줄에
회의 단위 지목 비율을 냅니다. 분모는 모델에게 보인 선별 슬롯 수의 합, 분자는 변경이 겨냥한
(주기, 슬롯) 의 고유 수입니다. 분자·분모를 그대로 찍으므로 정의를 바꿔도 다시 돌릴 일이 없습니다.

새로 만들어진 명제는 `transcript_units.run_key` 조인으로 읽습니다. 피드 한 틱 뒤에 채워지고
회수 경로로 끝난 주기는 비어 있습니다.

DB 는 앱과 같은 설정(`DatabaseSettings`, `.env` 의 `DATABASE_URL`)으로 붙습니다.

실행:
  uv run python scripts/live_cycles.py --note 0K9GVJT2C4Q1Z
"""

import argparse
import json
import sys
from collections.abc import Sequence

from pydantic import TypeAdapter
from sqlalchemy import create_engine, text

from heymoa.application.dto.live.cycle_record import CycleRecord, CycleRecordFailure
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.infrastructure.config.settings import DatabaseSettings

_RECORD: TypeAdapter[CycleRecord | CycleRecordFailure] = TypeAdapter(
    CycleRecord | CycleRecordFailure
)

_CYCLES = text(
    "SELECT run_key, from_sequence, to_sequence, status, failure, record"
    " FROM live_context_attempts WHERE note_id = :note_id ORDER BY run_key"
)
_CREATED = text(
    "SELECT run_key, candidate_ids FROM transcript_units"
    " WHERE note_id = :note_id AND run_key IS NOT NULL"
)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="회의 하나의 실시간 분류 주기를 시간순으로 찍습니다"
    )
    parser.add_argument("--note", required=True, type=_note, help="note 의 TSID")
    args = parser.parse_args(argv)
    note_id = str(args.note)

    engine = create_engine(DatabaseSettings().url)
    with engine.connect() as connection:
        cycles = connection.execute(_CYCLES, {"note_id": note_id}).all()
        created = {
            row.run_key: list(row.candidate_ids)
            for row in connection.execute(_CREATED, {"note_id": note_id})
        }
    engine.dispose()
    if not cycles:
        print(f"note {note_id} 에 기록된 주기가 없습니다", file=sys.stderr)
        return 1

    shown = targeted = 0
    for row in cycles:
        record = None if row.record is None else _RECORD.validate_python(row.record)
        if isinstance(record, CycleRecord):
            shown += len(record.proposals)
            targeted += len({c.target_slot for c in record.changes if c.target_slot is not None})
        _emit(
            run_key=row.run_key,
            from_sequence=row.from_sequence,
            to_sequence=row.to_sequence,
            status=row.status,
            failure=row.failure,
            record=None if record is None else record.model_dump(mode="json"),
            created_proposals=created.get(row.run_key, []),
        )
    _emit(shown=shown, targeted=targeted, ratio=None if shown == 0 else targeted / shown)
    return 0


def _note(value: str) -> Tsid:
    try:
        return parse_tsid(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"TSID 가 아닙니다: {value}") from error


def _emit(**line: object) -> None:
    print(json.dumps(line, ensure_ascii=False))


if __name__ == "__main__":
    sys.exit(main())
