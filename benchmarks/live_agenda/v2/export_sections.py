"""회의 뒤 확정(F0, student)으로 안건 섹션을 만들어 회의 간 분석 세션에 넘깁니다.

    uv run python -m benchmarks.live_agenda.v2.export_sections [--meetings a,b] [--role s]

출력은 `~/heymoa-experiments/live-agenda/sections/<회의id>.json` = `[{"title", "members": [요약 id]}]` 입니다. 안건 밖 요약은
넣지 않고, 섹션은 첫 소속 요약이 나온 순서입니다. 주입 없이 원래 전사를 씁니다. 이미 있는 파일은 건너뛰어 이어 돌립니다.
"""

import argparse
import asyncio
import json
from pathlib import Path

from benchmarks.live_agenda.assign import Item
from benchmarks.live_agenda.run import HOME, _load, _proposals
from benchmarks.live_agenda.timed import note
from benchmarks.live_agenda.v2.models import Codex, step
from benchmarks.live_agenda.v2.settle import settle

_TUNE = HOME.parent / "cross-meeting-links" / "tune-meetings.json"
OUT = HOME / "sections"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--meetings", default="")
    parser.add_argument("--role", default="s")
    parser.add_argument("--concurrency", type=int, default=3)
    parser.add_argument(
        "--out", default=str(OUT), help="다 만든 뒤 sections 로 옮겨 읽는 쪽이 빈 폴더를 보지 않게"
    )
    args = parser.parse_args()
    ids = args.meetings.split(",") if args.meetings else json.loads(_TUNE.read_text("utf-8"))
    asyncio.run(_export(ids, args.role, args.concurrency, Path(args.out)))


async def _export(ids: list[str], role: str, concurrency: int, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)  # noqa: ASYNC240 - 시작 때 한 번
    todo = [m for m in ids if not (out / f"{m}.json").exists()]
    meetings, _, _ = _load(todo)
    proposals = _proposals(todo)
    model, gate = Codex(role), asyncio.Semaphore(concurrency)

    async def one(mid: str) -> None:
        items = [
            Item(pid, kind, text, tuple(s - 1 for s in seqs))
            for pid, kind, text, seqs in proposals.get(mid, [])
            if kind != "AGENDA"
        ]
        async with gate:
            step.set({"meeting": mid, "role": role, "step": "export-F0"})
            got = await settle("F0", model, items, meetings[mid], None)
        if got.failed:
            note(f"섹션 {mid} 실패 — 다음 실행에서 다시")
            return
        first = {it.id: max(it.lines) for it in items}
        sections = [
            {
                "title": title,
                "members": sorted(
                    (p for p, a in got.members.items() if a == aid), key=first.__getitem__
                ),
            }
            for aid, title in got.agendas.items()
        ]
        sections = sorted(
            (s for s in sections if s["members"]), key=lambda s: first[s["members"][0]]
        )
        (out / f"{mid}.json").write_text(
            json.dumps(sections, ensure_ascii=False, indent=1), "utf-8"
        )
        note(f"섹션 {mid} {len(sections)}개")

    await asyncio.gather(*(one(m) for m in todo))
    note(f"섹션 끝: {len(list(out.glob('*.json')))}/{len(ids)}")  # noqa: ASYNC240


if __name__ == "__main__":
    main()
