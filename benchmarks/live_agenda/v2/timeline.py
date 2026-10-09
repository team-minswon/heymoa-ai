"""사용자가 보는 타임라인을 회의 하나에 한 장으로 그립니다. 모델은 부르지 않습니다.

    uv run python -m benchmarks.live_agenda.v2.timeline <회차 폴더>

회차 폴더의 preds.pkl 을 읽어 `timelines/<회의id>-<역할>.md` 를 씁니다. 바퀴마다 그때 보이던 안건 띠, 새로 생긴 안건,
들어온 요약과 그 소속, 새 관계를 시간 순서로 적고, 끝에 회의 뒤 섹션(F0)을 붙입니다. 사람이 직접 읽고, 판정자도 이
한 장을 통째로 봅니다.
"""

import pickle
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

from benchmarks.live_agenda.assign import Item
from benchmarks.live_agenda.run import build_cases
from benchmarks.live_agenda.v2.link import LinkRun
from benchmarks.live_agenda.v2.settle import Settled

__all__ = ["render"]

_CONTENT = 90


def render(items: Sequence[Item], link: LinkRun, settled: Settled) -> str:
    by_id = {i.id: i for i in items}
    number = {i.id: n for n, i in enumerate(sorted(items, key=lambda i: max(i.lines)), start=1)}
    out = ["# 회의 중"]
    seen_agendas: dict[int, str] = {}
    seen_edges: set[tuple[str, str, str]] = set()
    seen_members: dict[str, int] = {}
    for (rnd, arrived, dead), (upto, st, _) in zip(link.rounds, link.snapshots, strict=True):
        band = Counter(st.members[p] for p in arrived if p in st.members).most_common(1)
        shown = st.agendas.get(band[0][0], "?") if band else "(띠 없음)"
        out.append(
            f"\n## 묶음 {rnd} · 전사 {upto + 1}줄까지 · 띠: {shown}{' · 호출 실패' if dead else ''}"
        )
        for aid, title in st.agendas.items():
            if aid not in seen_agendas:
                out.append(f"- 새 안건 「{title}」")
            elif seen_agendas[aid] != title:
                out.append(f"- 안건 이름 바뀜 「{seen_agendas[aid]}」→「{title}」")
        late = [p for p, a in st.members.items() if p not in arrived and seen_members.get(p) != a]
        if late:
            out.append(f"- 앞선 요약 {len(late)}개가 안건에 소급해 붙음")
        for p in arrived:
            where = st.agendas.get(st.members[p], "?") if p in st.members else "대기"
            out.append(f"- P{number[p]} ({by_id[p].kind}) {by_id[p].content[:_CONTENT]} → {where}")
        for s, t, d in st.edges:
            if (s, t, d) not in seen_edges:
                out.append(f"  - 관계 {t}: P{number[s]} → P{number[d]}")
        seen_agendas, seen_edges, seen_members = dict(st.agendas), set(st.edges), dict(st.members)
    out.append("\n# 회의 뒤 섹션")
    for aid, title in settled.agendas.items():
        members = sorted(
            (p for p, a in settled.members.items() if a == aid), key=lambda p: number[p]
        )
        out.append(f"\n## {title} ({len(members)}개)")
        out += [f"- P{number[p]} ({by_id[p].kind}) {by_id[p].content[:_CONTENT]}" for p in members]
    outside = [p for p, a in settled.members.items() if a is None]
    out.append(f"\n안건 밖 요약 {len(outside)}개")
    return "\n".join(out) + "\n"


def main() -> None:
    run_dir = Path(sys.argv[1])
    preds = pickle.loads((run_dir / "preds.pkl").read_bytes())  # noqa: S301 - 이 실험이 쓴 회차 기록
    cases = build_cases(sorted({m for m, _ in preds}))
    (run_dir / "timelines").mkdir(exist_ok=True)
    for (mid, role), p in preds.items():
        items = [i for i in cases[mid][2] if i.kind != "AGENDA"]
        (run_dir / "timelines" / f"{mid}-{role}.md").write_text(
            render(items, p["L1"], p["F0"]), "utf-8"
        )


if __name__ == "__main__":
    main()
