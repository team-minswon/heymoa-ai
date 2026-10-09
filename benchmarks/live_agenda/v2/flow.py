"""흐름 단서 접기입니다(설계 06). 연결·이탈 노드가 남긴 기록만 읽고 모델은 부르지 않습니다.

    uv run python -m benchmarks.live_agenda.v2.flow <회차 폴더> [회의 id] [역할]

단서는 켜짐·꺼짐·보류 사건으로 냅니다. 미관측(호출 실패) 바퀴는 증거로 세지 않고 그 단서를 보류합니다. 연속 확인은
단서마다 그 단서가 관측된 단위(이탈은 묶음, 나머지는 연결 바퀴)로 셉니다. 해석은 인앱 에이전트가 합니다.
"""

import pickle
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from benchmarks.live_agenda.assign import Item
from benchmarks.live_agenda.run import build_cases
from benchmarks.live_agenda.v2.drift import DriftRun
from benchmarks.live_agenda.v2.link import LinkRun

__all__ = ["CuePolicy", "fold_cues"]

_OUTCOME = {"DECISION", "ACTION_ITEM"}
_ASKS = {"ISSUE", "QUESTION"}


@dataclass(frozen=True, slots=True)
class CuePolicy:
    """출발값입니다. 기준선은 사용자가 정합니다(설계 06 5절)."""

    confirm: int = 2
    gap_summaries: int = 6
    """결정·할 일 없이 한 안건에 붙은 요약이 이만큼이면 결정 공백 후보입니다."""
    challenges: int = 3
    unanswered_rounds: int = 4
    """문제·질문이 대응 간선 없이 이만큼 연결 바퀴를 지나면 후보입니다."""
    scatter: float = 0.6


@dataclass
class _Track:
    streak: int = 0
    on: bool = False


def fold_cues(
    items: Sequence[Item], link: LinkRun, drift: DriftRun, policy: CuePolicy | None = None
) -> list[dict[str, Any]]:
    policy = policy or CuePolicy()
    by_id = {i.id: i for i in items}
    out: list[dict[str, Any]] = []
    tracks: dict[tuple[str, int | None], _Track] = {}

    def step(
        cue: str, agenda: int | None, hit: bool | None, at: int, value: Any, ev: list[str]
    ) -> None:
        t = tracks.setdefault((cue, agenda), _Track())
        if hit is None:
            out.append({"cue": cue, "state": "보류", "batch": at, "agenda": agenda})
            return
        t.streak = t.streak + 1 if hit else 0
        if hit and not t.on and t.streak >= policy.confirm:
            t.on = True
            out.append(
                {
                    "cue": cue,
                    "state": "켜짐",
                    "batch": at,
                    "agenda": agenda,
                    "value": value,
                    "evidence": ev,
                }
            )
        elif not hit and t.on:
            t.on = False
            out.append({"cue": cue, "state": "꺼짐", "batch": at, "agenda": agenda})

    for n, (obs, start) in enumerate(zip(drift.observed, drift.starts, strict=True)):
        step("이탈", None, None if obs == "실패" else start is not None, n, start, [])

    asked: dict[str, int] = {}
    for k, ((rnd, arrived, dead), (_, st, _)) in enumerate(
        zip(link.rounds, link.snapshots, strict=True)
    ):
        for aid in st.agendas:
            mem = [p for p, a in st.members.items() if a == aid and p in by_id]
            mem.sort(key=lambda p: max(by_id[p].lines))
            last = max((i for i, p in enumerate(mem) if by_id[p].kind in _OUTCOME), default=-1)
            since = mem[last + 1 :]
            gap = None if dead else len(since) >= policy.gap_summaries
            step("결정 공백", aid, gap, rnd, len(since), since[-3:])
            fight = [e for e in st.edges if e[1] == "CHALLENGES" and e[0] in since and e[2] in mem]
            step(
                "반박 누적",
                aid,
                None if dead else len(fight) >= policy.challenges,
                rnd,
                len(fight),
                [e[0] for e in fight][-3:],
            )
        answered = {e[2] for e in st.edges if e[1] == "ADDRESSES"}
        for p in arrived:
            if by_id[p].kind in _ASKS:
                asked.setdefault(p, k)
        stale = [
            p for p, k0 in asked.items() if p not in answered and k - k0 >= policy.unanswered_rounds
        ]
        step("대응 없는 질문", None, None if dead else bool(stale), rnd, len(stale), stale[-3:])
        waiting = [p for p in arrived if p in st.waiting]
        ratio = len(waiting) / len(arrived) if arrived else 0.0
        step(
            "흩어짐",
            None,
            None if dead or not arrived or not st.agendas else ratio >= policy.scatter,
            rnd,
            round(ratio, 2),
            waiting[-3:],
        )
    return sorted(out, key=lambda e: e["batch"])


def main() -> None:
    run_dir = Path(sys.argv[1])
    preds = pickle.loads((run_dir / "preds.pkl").read_bytes())  # noqa: S301 - 이 실험이 직접 쓴 회차 기록
    want = set(sys.argv[2:3]) or {m for m, _ in preds}
    roles = set(sys.argv[3:4]) or {r for _, r in preds}
    cases = build_cases(sorted(want))
    for (mid, role), p in sorted(preds.items()):
        if mid not in want or role not in roles:
            continue
        _, _, items = cases[mid]
        events = fold_cues([i for i in items if i.kind != "AGENDA"], p["L1"], p["drift"])
        print(f"## {mid} {role}")
        for e in events:
            if e["state"] != "보류":
                print(e)


if __name__ == "__main__":
    main()
