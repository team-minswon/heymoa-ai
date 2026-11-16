"""채팅 턴의 층별 지연을 축을 흔들어 가며 모읍니다 (APP-319).

**타이밍을 여기서 다시 재지 않습니다.** `TurnMetrics`가 내는 로그 한 줄을 받아 모읍니다.
두 벌로 재면 둘이 갈라지고, 그때 어느 쪽을 믿을지 정할 근거가 없습니다.

키가 없으면 아무것도 안 합니다. 수동 실행 전용입니다 (LLM 호출이라 과금됩니다).

축은 한 번에 하나만 흔들고(OFAT), 회차는 섞어서 돕니다. 순서대로 돌리면 나중에 돈 축이
프롬프트 캐시 덕을 봐서, 표가 그 이득을 축의 효과로 적습니다.

**cold와 warm은 관측한 것으로 가릅니다.** 회차 번호로 정하지 않습니다. 축이 같은 노트를
쓰면 두 번째 칸의 첫 회차는 이미 데워져 있어서, 번호로 적으면 그 행이 거짓말을 합니다.

실행:
  MEASURE_WORKSPACE_ID=... MEASURE_NOTE_IDS=짧음:0N1,긺:0N2 \
    uv run python -m scripts.measure_chat_latency
"""

import asyncio
import logging
import os
import statistics
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from typing import Any
from uuid import uuid4

from heymoa.application.policies.nodes import Effort
from heymoa.infrastructure.policies.loading import load_policies

MESSAGE = "이 회의에서 정해진 것을 세 줄로 정리해 주세요."
METRIC_LOGGER = "heymoa.infrastructure.observability.metrics"

EFFORT_ROUNDS = 10
"""결정을 가르는 축이라 회차를 더 씁니다."""

OTHER_ROUNDS = 3

COLUMNS = ("first_token_ms", "entry_ms", "ttft_model_ms", "residual_ms", "reasoning_tokens")


@dataclass(slots=True)
class Cell:
    """축 하나를 흔든 한 칸입니다."""

    axis: str
    label: str
    model: str | None = None
    effort: Effort | None = None
    note_id: str | None = None
    rounds: int = OTHER_ROUNDS
    rows: list[dict[str, str]] = field(default_factory=list)
    error: str = ""


class _Rows(logging.Handler):
    """지표 한 줄을 `이름=값` 사전으로 받아 둡니다."""

    def __init__(self) -> None:
        super().__init__(level=logging.INFO)
        self.rows: list[dict[str, str]] = []

    def emit(self, record: logging.LogRecord) -> None:
        message = record.getMessage()
        if "first_token_ms" not in message:
            return
        self.rows.append(dict(p.split("=", 1) for p in message.split() if "=" in p))


def _cells(note_ids: dict[str, str]) -> list[Cell]:
    first_note = next(iter(note_ids.values()))
    cells = [
        Cell("effort", "minimal", effort=Effort.MINIMAL, rounds=EFFORT_ROUNDS),
        Cell("effort", "low", effort=Effort.LOW, rounds=EFFORT_ROUNDS),
        Cell("model", "gpt-5", model="openai/gpt-5"),
        Cell("model", "gpt-5-mini", model="openai/gpt-5-mini"),
    ]
    cells += [Cell("전사 길이", label, note_id=note) for label, note in note_ids.items()]
    for cell in cells:
        cell.note_id = cell.note_id or first_note
    return cells


def _tweaked(policy: Any, cell: Cell) -> Any:
    """그 칸의 축만 바꾼 정책입니다. `profiles.yml` 자체는 안 건드립니다.

    **`model_copy(update=...)`를 안 씁니다.** 그쪽은 validator 를 건너뛰어서, 칸이 준
    맨이름이 그대로 호출 인자가 됩니다 — 그 회차는 게이트웨이 404 만 재고 끝납니다.
    """
    update = {k: v for k, v in (("model", cell.model), ("effort", cell.effort)) if v is not None}
    raw = policy.model_dump()
    for spec in raw["profiles"].values():
        spec["orchestrator"] = spec["orchestrator"] | update
    return type(policy).model_validate(raw)


async def _turn(cell: Cell, workspace_id: str) -> None:
    """턴 하나를 끝까지 돌립니다. 회차마다 새 chat을 써서 이력이 축을 오염시키지 않게 합니다."""
    from heymoa.application.dto.credentials import ToolCredentialsDto
    from heymoa.domain.entities.chat import ChatTurn
    from heymoa.infrastructure import container as container_module
    from heymoa.infrastructure.container.lanes.chat import ChatLane
    from heymoa.presentation.schemas.events import entry_of

    policies = load_policies()
    # 조립에 이 턴만의 정책을 넘깁니다. `profiles.yml`은 안 건드립니다.
    tweaked = replace(policies, chat=_tweaked(policies.chat, cell))
    chat = ChatLane(entry_of)
    async with container_module.container(policies=tweaked, lanes=(chat,)):
        turn = ChatTurn(
            chat_id=uuid4().hex[:13].upper(),
            message=MESSAGE,
            workspace_id=workspace_id,
            note_ids=(cell.note_id,) if cell.note_id else (),
            requested_by="APP-319",
        )
        async for _ in chat.service(turn, ToolCredentialsDto({})):
            pass


def _rounds(cells: list[Cell]) -> Iterator[tuple[int, Cell]]:
    """회차를 섞어서 냅니다. 한 칸을 몰아 돌리면 캐시 상태가 칸마다 달라집니다."""
    for index in range(max(cell.rounds for cell in cells)):
        for cell in cells:
            if index < cell.rounds:
                yield index, cell


async def _collect(cells: list[Cell], workspace_id: str, rows: _Rows) -> None:
    for index, cell in _rounds(cells):
        before = len(rows.rows)
        try:
            await _turn(cell, workspace_id)
        except Exception as exc:  # noqa: BLE001 — 한 칸이 터져도 남은 칸은 계속 돕니다.
            cell.error = f"{type(exc).__name__}: {exc}"
            print(f"  {cell.axis}={cell.label} {index}회차 실패: {cell.error}", file=sys.stderr)
            continue
        for row in rows.rows[before:]:
            row["cold"] = _cold(row)
            cell.rows.append(row)


def _cold(row: dict[str, str]) -> str:
    """캐시에서 한 토큰도 안 읽었으면 cold입니다. 회차 번호로 정하지 않습니다."""
    return "예" if _number(row.get("cache_read_tokens")) in (0, None) else "아니오"


def _number(text: str | None) -> int | None:
    """지표 값은 음수도 됩니다. `residual_ms`와 `ttft_model_ms`가 남은 몫이라 그렇습니다."""
    try:
        return int(text or "")
    except ValueError:
        return None


def _stat(rows: list[dict[str, str]], column: str) -> str:
    """중앙값과 최소·최대입니다. 평균은 캐시가 갈린 회차를 한 칸에 뭉갭니다."""
    values = [n for n in (_number(r.get(column)) for r in rows) if n is not None]
    if not values:
        return "—"
    return f"{round(statistics.median(values))} ({min(values)}~{max(values)})"


def _table(cells: list[Cell]) -> str:
    header = "| 축 | 값 | cold | 회차 | " + " | ".join(COLUMNS) + " | cache_read |"
    lines = [header, "|" + "---|" * (5 + len(COLUMNS))]
    for cell in cells:
        if cell.error and not cell.rows:
            lines.append(f"| {cell.axis} | {cell.label} | — | 0 | " + "— | " * len(COLUMNS) + "— |")
            continue
        for cold in ("예", "아니오"):
            rows = [r for r in cell.rows if r["cold"] == cold]
            if not rows:
                continue
            stats = " | ".join(_stat(rows, column) for column in COLUMNS)
            lines.append(
                f"| {cell.axis} | {cell.label} | {cold} | {len(rows)} | {stats} "
                f"| {_stat(rows, 'cache_read_tokens')} |"
            )
    return "\n".join(lines)


def _notes() -> dict[str, str]:
    """`짧음:0N1,긺:0N2` 형태입니다. 전사 길이 축이 여기서 정해집니다."""
    raw = os.environ.get("MEASURE_NOTE_IDS", "")
    return dict(part.split(":", 1) for part in raw.split(",") if ":" in part)


def main() -> None:
    from heymoa.infrastructure.container import Settings

    settings = Settings.from_env()
    if not settings.llm.api_key.get_secret_value():
        print("OPENAI_API_KEY가 없습니다. 아무것도 안 합니다.")
        return
    workspace_id = os.environ.get("MEASURE_WORKSPACE_ID", "")
    note_ids = _notes()
    if not workspace_id or not note_ids:
        print("MEASURE_WORKSPACE_ID와 MEASURE_NOTE_IDS가 없습니다. 아무것도 안 합니다.")
        return

    rows = _Rows()
    logging.getLogger(METRIC_LOGGER).addHandler(rows)
    logging.getLogger(METRIC_LOGGER).setLevel(logging.INFO)

    cells = _cells(note_ids)
    asyncio.run(_collect(cells, workspace_id, rows))
    print(_table(cells))
    for cell in cells:
        if cell.error:
            print(f"\n{cell.axis}={cell.label} 실패: {cell.error}")


if __name__ == "__main__":
    main()
