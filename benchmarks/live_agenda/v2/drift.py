"""이탈 노드입니다. 묶음마다 이탈 시작 줄을 묻고, 알림은 D0(바로)·D1(다음 묶음까지 이어질 때 한 번)으로 냅니다."""

from collections.abc import Sequence
from dataclasses import dataclass, field

import tiktoken

from benchmarks.live_agenda.v2.link import BATCH_LINES, LinkRun
from benchmarks.live_agenda.v2.models import Codex
from benchmarks.live_agenda.v2.prompts import prompt

__all__ = ["DriftRun", "run_drift"]

_CONTEXT = 6
_OPENING = 10
"""회의 목적은 따로 없으므로 회의 첫 줄들을 목적의 단서로 줍니다(그 시점에 이미 지난 대화라 미래 정보가 아님)."""
_ENC = tiktoken.get_encoding("o200k_base")
_SCHEMA = {
    "type": "object",
    "properties": {"start": {"type": ["integer", "null"]}, "reason": {"type": "string"}},
    "required": ["start", "reason"],
    "additionalProperties": False,
}


@dataclass
class DriftRun:
    starts: list[int | None]
    """묶음마다 이탈이 시작된 줄 위치(전사 기준, 0부터) 또는 None."""
    alerts_d0: list[int] = field(default_factory=list)
    alerts_d1: list[int] = field(default_factory=list)
    unconfirmed: int = 0
    """D1 에서 마지막 묶음이라 확인 기회가 없던 이탈 수입니다."""
    calls: int = 0
    failures: int = 0
    tokens_in: int = 0


async def run_drift(model: Codex, lines: Sequence[tuple[str, str]], link: LinkRun) -> DriftRun:
    """안건 제목은 그 시점까지의 연결 노드 상태에서 가져옵니다(미래 정보 없음)."""
    run = DriftRun([])
    for start in range(0, len(lines), BATCH_LINES):
        batch = lines[start : start + BATCH_LINES]
        titles = _titles_at(link, start)
        human = "\n".join(
            [
                "회의 첫머리(목적의 단서):",
                *[f"  [{s}] {t[:120]}" for s, t in lines[: min(_OPENING, start)]],
                "핵심 안건: " + (" · ".join(titles) or "(아직 없음)"),
                "최근 대화(판단 대상 아님):",
                *[f"  [{s}] {t}" for s, t in lines[max(0, start - _CONTEXT) : start]],
                "이번 묶음:",
                *[f"{i} [{s}] {t}" for i, (s, t) in enumerate(batch, start=1)],
            ]
        )
        run.calls += 1
        run.tokens_in += len(_ENC.encode(prompt("drift") + human))
        out = await model.ask(prompt("drift"), human, _SCHEMA)
        if out is None:
            run.failures += 1
            run.starts.append(None)
            continue
        s = out.get("start")
        run.starts.append(start + s - 1 if isinstance(s, int) and 1 <= s <= len(batch) else None)
    _alerts(run)
    return run


def _titles_at(link: LinkRun, line: int) -> list[str]:
    seen = [state for upto, state, _ in link.snapshots if upto < line]
    return list(seen[-1].agendas.values()) if seen else []


def _alerts(run: DriftRun) -> None:
    """같은 이탈 = 이탈 묶음이 끊김 없이 이어진 동안. 한 이탈에 알림은 하나입니다."""
    in_episode = False
    for k, s in enumerate(run.starts):
        positive = s is not None
        if positive and not in_episode:
            run.alerts_d0.append(s)
            nxt = run.starts[k + 1] if k + 1 < len(run.starts) else None
            if k + 1 >= len(run.starts):
                run.unconfirmed += 1
            elif nxt is not None:
                run.alerts_d1.append(s)
        in_episode = positive
