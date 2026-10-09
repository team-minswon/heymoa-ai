"""이탈 노드입니다. 묶음마다 이탈 시작 줄을 묻고, 알림은 D0(바로)·D1(다음 묶음까지 이어질 때 한 번)으로 냅니다."""

from collections.abc import Sequence
from dataclasses import dataclass, field

import tiktoken

from benchmarks.live_agenda.v2.link import LinkRun
from benchmarks.live_agenda.v2.models import Codex
from benchmarks.live_agenda.v2.prompts import prompt
from benchmarks.live_agenda.v2.windows import batches, context, opening, sentence_cut

__all__ = ["Alert", "DriftRun", "run_drift", "titles_at"]

_ENC = tiktoken.get_encoding("o200k_base")
_SCHEMA = {
    "type": "object",
    "properties": {"start": {"type": ["integer", "null"]}, "reason": {"type": "string"}},
    "required": ["start", "reason"],
    "additionalProperties": False,
}


@dataclass(frozen=True, slots=True)
class Alert:
    start: int
    """모델이 짚은 이탈 시작 줄입니다."""
    sent_batch: int
    """알림을 실제로 보낸 묶음 번호입니다. D1 은 확인한 다음 묶음입니다."""


@dataclass
class DriftRun:
    starts: list[int | None]
    """묶음마다 이탈이 시작된 줄 위치(전사 기준, 0부터) 또는 None."""
    spans: list[tuple[int, int]] = field(default_factory=list)
    observed: list[str] = field(default_factory=list)
    """묶음마다 「판정」·「건너뜀」(요약이 나옴)·「실패」입니다. 실패는 이탈 아님이 아니라 미관측입니다."""
    alerts_d0: list[Alert] = field(default_factory=list)
    alerts_d1: list[Alert] = field(default_factory=list)
    unconfirmed: int = 0
    """D1 에서 마지막 묶음이라 확인 기회가 없던 이탈 수입니다."""
    calls: int = 0
    failures: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    skipped: int = 0
    system_tokens: int = 0
    """고정부(지시문) 토큰 × 호출 수입니다. 캐시를 뺀 비용 추정에 씁니다."""


async def run_drift(
    model: Codex, lines: Sequence[tuple[str, str]], link: LinkRun, busy: set[int]
) -> DriftRun:
    """안건 제목은 그 시점까지의 연결 노드 상태에서 가져옵니다(미래 정보 없음).

    `busy` 는 요약이 나온 묶음 번호입니다. 그 묶음은 회의 내용을 말하고 있었으므로 이탈 노드를 부르지 않고 「없음」
    으로 둡니다 — 무관한 잡담에서는 요약이 거의 나오지 않습니다. 운영에서는 추출 결과로 이미 알고 있는 문입니다.
    """
    run = DriftRun([], spans=batches(lines))
    for n, (start, end) in enumerate(run.spans):
        batch = lines[start:end]
        if n in busy:
            run.skipped += 1
            run.observed.append("건너뜀")
            run.starts.append(None)
            continue
        titles = titles_at(link, start)
        human = "\n".join(
            [
                "회의 첫머리(목적의 단서):",
                *[f"  [{s}] {sentence_cut(t)}" for s, t in opening(lines, start)],
                "핵심 안건: " + (" · ".join(titles) or "(아직 없음)"),
                "최근 대화(판단 대상 아님):",
                *[f"  [{s}] {t}" for s, t in context(lines, start)],
                "이번 묶음:",
                *[f"{i} [{s}] {t}" for i, (s, t) in enumerate(batch, start=1)],
            ]
        )
        run.calls += 1
        run.tokens_in += len(_ENC.encode(prompt("drift") + human))
        run.system_tokens += len(_ENC.encode(prompt("drift")))
        out = await model.ask(prompt("drift"), human, _SCHEMA)
        if out is None:
            run.failures += 1
            run.observed.append("실패")
            run.starts.append(None)
            continue
        run.tokens_out += len(_ENC.encode(str(out)))
        run.observed.append("판정")
        s = out.get("start")
        run.starts.append(start + s - 1 if isinstance(s, int) and 1 <= s <= len(batch) else None)
    _alerts(run)
    return run


def titles_at(link: LinkRun, line: int) -> list[str]:
    seen = [state for upto, state, _ in link.snapshots if upto < line]
    return list(seen[-1].agendas.values()) if seen else []


def _alerts(run: DriftRun) -> None:
    """같은 이탈 = 이탈 묶음이 끊김 없이 이어진 동안. 한 이탈에 알림은 하나입니다."""
    in_episode = False
    for k, s in enumerate(run.starts):
        positive = s is not None
        if s is not None and not in_episode:
            run.alerts_d0.append(Alert(s, k))
            nxt = run.starts[k + 1] if k + 1 < len(run.starts) else None
            if k + 1 >= len(run.starts):
                run.unconfirmed += 1
            elif nxt is not None:
                run.alerts_d1.append(Alert(s, k + 1))
        in_episode = positive
