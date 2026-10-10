"""회의 뒤 안건 섹션을 회의 간에 같은 주제·하위·상위·관련 없음으로 잇습니다(회의 간 연결 세션 요청, 10-10).

    uv run python -m benchmarks.live_agenda.v2.hierarchy ops:0R1Q3V9N6P4NH,ami:ES2002

묶음 안에서 뒤 회의의 섹션 B 마다 앞 회의 섹션 중 임베딩(로컬 e5-small, 제목 + 소속 요약 본문) 상위 3개를 후보 A 로
둡니다. luna medium 이 예측하고, Sonnet 과 sol(medium)이 같을 때만 정답(`agreed`)입니다. 결과는
`section-hierarchy/<묶음id>.jsonl` 한 줄이 쌍 하나입니다.
"""

import asyncio
import json
import sys
from typing import Any

from benchmarks.live_agenda.run import HOME
from benchmarks.live_agenda.timed import note
from benchmarks.live_agenda.v2.models import Codex, sonnet, step
from benchmarks.live_agenda.v2.prompts import prompt
from benchmarks.meeting_links.retrieval import _embed

_SRC = HOME.parent / "cross-meeting-links"
_OUT = HOME / "section-hierarchy"
_TOP = 3
_MEMBERS = 8
_GRADES = ["SAME", "CHILD", "PARENT", "NONE"]


def main() -> None:
    if sys.argv[1:2] == ["--all"]:
        asyncio.run(_all(sys.argv[2].split(",")))
    elif sys.argv[1:2] == ["--two"]:
        asyncio.run(_two(sys.argv[2].split(",")))
    elif sys.argv[1:2] == ["--five"]:
        asyncio.run(_five(sys.argv[2].split(",")))
    else:
        asyncio.run(_run(sys.argv[1].split(",")))


async def _all(series_ids: list[str]) -> None:
    """뒤 회의 섹션 × 앞 회의 섹션 전부를 luna medium·Sonnet·sol 이 「이어짐/없음」으로 판정해, 후보 상위 3 밖의 놓침을 잽니다."""
    luna, sol, gate, grades = Codex("sm"), Codex("sol"), asyncio.Semaphore(3), ["LINKED", "NONE"]
    holdout = set(json.loads((_SRC / "holdout-ops.json").read_text("utf-8"))["meetings"])
    out_dir = HOME / "section-hierarchy-all"
    out_dir.mkdir(parents=True, exist_ok=True)
    for sid in series_ids:
        raw = _series(sid)
        order = [m["id"] for m in raw["meetings"]]
        secs = _sections(raw, holdout)
        vecs = _embed(tuple(f"passage: {s['title']}. " + " ".join(s["body"]) for s in secs))
        limit = asyncio.Semaphore(4)

        async def one(
            i: int,
            secs: Any = secs,
            order: Any = order,
            vecs: Any = vecs,
            limit: Any = limit,
            sid: str = sid,
        ) -> list[dict[str, Any]]:
            b = secs[i]
            earlier = [
                j
                for j, a in enumerate(secs)
                if order.index(a["meeting"]) < order.index(b["meeting"])
            ]
            if not earlier:
                return []
            ranked = sorted(earlier, key=lambda j: -float(vecs[j] @ vecs[i]))
            labels = [f"A{k}" for k in range(1, len(ranked) + 1)]
            human = f"B (뒤 회의)\n{_render(b)}\n\n" + "\n\n".join(
                f"{lab} (앞 회의)\n{_render(secs[j])}"
                for lab, j in zip(labels, ranked, strict=True)
            )
            schema = _schema(labels)
            schema["properties"]["pairs"]["items"]["properties"]["grade"]["enum"] = grades
            system = prompt("hierarchy2")
            step.set({"meeting": b["meeting"], "role": "hier", "step": "hierarchy-all"})
            async with limit:
                outs = await asyncio.gather(
                    luna.ask(system, human, schema),
                    sonnet(system, human, schema, gate),
                    sol.ask(system, human, schema),
                )
            got = [
                {p["a"]: p["grade"] for p in (o or {}).get("pairs", []) if p.get("a") in labels}
                for o in outs
            ]
            rows = []
            for rank, (lab, j) in enumerate(zip(labels, ranked, strict=True), start=1):
                lu, so, sl = (g.get(lab) for g in got)
                rows.append(
                    {
                        "series": sid,
                        "a": secs[j]["key"],
                        "a_title": secs[j]["title"],
                        "b": b["key"],
                        "b_title": b["title"],
                        "rank": rank,
                        "in_top3": rank <= _TOP,
                        "luna": lu,
                        "sonnet": so,
                        "sol": sl,
                        "agreed": so if so is not None and so == sl else None,
                    }
                )
            return rows

        rows = [r for rs in await asyncio.gather(*(one(i) for i in range(len(secs)))) for r in rs]
        (out_dir / f"{sid.replace(':', '_')}.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8"
        )
        linked = [r for r in rows if r["agreed"] == "LINKED"]
        judged = [r for r in rows if r["agreed"] and r["luna"]]
        tp = sum(1 for r in judged if r["agreed"] == r["luna"] == "LINKED")
        pred = sum(1 for r in judged if r["luna"] == "LINKED")
        gold = sum(1 for r in judged if r["agreed"] == "LINKED")
        note(
            f"전 쌍 {sid}: 쌍 {len(rows)} · 합의 {sum(1 for r in rows if r['agreed'])} · 합의 이어짐 {len(linked)} · "
            f"후보 밖 {sum(1 for r in linked if not r['in_top3'])}/{len(linked)} · luna 정밀도 {tp}/{pred} · 재현율 {tp}/{gold}"
        )


async def _two(series_ids: list[str]) -> None:
    """같은 쌍을 luna medium 으로 「이어짐/없음」 두 등급만 다시 매기고, 다섯 등급 합의를 둘로 접은 정답과 맞댑니다."""
    luna, grades = Codex("sm"), ["LINKED", "NONE"]
    holdout = set(json.loads((_SRC / "holdout-ops.json").read_text("utf-8"))["meetings"])
    out_dir = HOME / "section-hierarchy-2"
    out_dir.mkdir(parents=True, exist_ok=True)
    fold = lambda g: None if g is None else ("NONE" if g == "NONE" else "LINKED")  # noqa: E731
    tp = fp = fn = 0
    for sid in series_ids:
        name = sid.replace(":", "_")
        rows = [
            json.loads(x)
            for x in (HOME / "section-hierarchy-5" / f"{name}.jsonl")
            .read_text("utf-8")
            .splitlines()
        ]
        secs = {s["key"]: s for s in _sections(_series(sid), holdout)}
        by_b: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            by_b.setdefault(r["b"], []).append(r)
        limit = asyncio.Semaphore(4)

        async def one(
            b: str, group: list[dict[str, Any]], secs: Any = secs, limit: Any = limit
        ) -> None:
            labels = [f"A{k}" for k in range(1, len(group) + 1)]
            human = f"B (뒤 회의)\n{_render(secs[b])}\n\n" + "\n\n".join(
                f"{lab} (앞 회의)\n{_render(secs[r['a']])}"
                for lab, r in zip(labels, group, strict=True)
            )
            schema = _schema(labels)
            schema["properties"]["pairs"]["items"]["properties"]["grade"]["enum"] = grades
            async with limit:
                out = await luna.ask(prompt("hierarchy2"), human, schema)
            got = {p["a"]: p["grade"] for p in (out or {}).get("pairs", []) if p.get("a") in labels}
            for lab, r in zip(labels, group, strict=True):
                r["luna2"] = got.get(lab)

        await asyncio.gather(*(one(b, g) for b, g in by_b.items()))
        for r in rows:
            s5, o5 = fold(r.get("sonnet5")), fold(r.get("sol5"))
            r["agreed2"] = s5 if s5 is not None and s5 == o5 else None
            if r["agreed2"] and r["luna2"]:
                tp += r["agreed2"] == "LINKED" and r["luna2"] == "LINKED"
                fp += r["agreed2"] == "NONE" and r["luna2"] == "LINKED"
                fn += r["agreed2"] == "LINKED" and r["luna2"] == "NONE"
        (out_dir / f"{name}.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8"
        )
        note(f"두 등급 {sid} 끝")
    note(f"두 등급 합계: 정밀도 {tp}/{tp + fp} · 재현율 {tp}/{tp + fn}")


async def _five(series_ids: list[str]) -> None:
    """같은 쌍을 판정자 둘(Sonnet·sol)만 다섯 등급으로 다시 매깁니다. `RELATED` 는 이어지지만 위아래가 아닌 것입니다."""
    out_dir = HOME / "section-hierarchy-5"
    out_dir.mkdir(parents=True, exist_ok=True)
    holdout = set(json.loads((_SRC / "holdout-ops.json").read_text("utf-8"))["meetings"])
    sol, gate, grades = Codex("sol"), asyncio.Semaphore(3), [*_GRADES[:3], "RELATED", "NONE"]
    for sid in series_ids:
        name = sid.replace(":", "_")
        rows = [json.loads(x) for x in (_OUT / f"{name}.jsonl").read_text("utf-8").splitlines()]
        secs = {s["key"]: s for s in _sections(_series(sid), holdout)}
        by_b: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            by_b.setdefault(r["b"], []).append(r)

        async def one(b: str, group: list[dict[str, Any]], secs: Any = secs) -> None:
            labels = [f"A{k}" for k in range(1, len(group) + 1)]
            human = f"B (뒤 회의)\n{_render(secs[b])}\n\n" + "\n\n".join(
                f"{lab} (앞 회의)\n{_render(secs[r['a']])}"
                for lab, r in zip(labels, group, strict=True)
            )
            schema = _schema(labels)
            schema["properties"]["pairs"]["items"]["properties"]["grade"]["enum"] = grades
            outs = await asyncio.gather(
                sonnet(prompt("hierarchy5"), human, schema, gate),
                sol.ask(prompt("hierarchy5"), human, schema),
            )
            got = [
                {p["a"]: p["grade"] for p in (o or {}).get("pairs", []) if p.get("a") in labels}
                for o in outs
            ]
            for lab, r in zip(labels, group, strict=True):
                r["sonnet5"], r["sol5"] = got[0].get(lab), got[1].get(lab)
                r["agreed5"] = (
                    r["sonnet5"] if r["sonnet5"] is not None and r["sonnet5"] == r["sol5"] else None
                )

        limit = asyncio.Semaphore(4)

        async def bounded(
            b: str, group: list[dict[str, Any]], limit: asyncio.Semaphore = limit, one: Any = one
        ) -> None:
            async with limit:
                await one(b, group)

        await asyncio.gather(*(bounded(b, g) for b, g in by_b.items()))
        (out_dir / f"{name}.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8"
        )
        agreed = [r for r in rows if r["agreed5"]]
        note(
            f"다섯 등급 {sid}: 쌍 {len(rows)} · 합의 {len(agreed)} · NONE 아닌 합의 {sum(1 for r in agreed if r['agreed5'] != 'NONE')}"
        )


def _series(sid: str) -> dict[str, Any]:
    for path in [*(_SRC / "series").glob("*.json"), *(_SRC / "series-ops").glob("*.json")]:
        raw = json.loads(path.read_text("utf-8"))
        if raw["id"] == sid:
            return raw
    raise SystemExit(f"묶음을 못 찾았습니다: {sid}")


def _sections(raw: dict[str, Any], holdout: set[str]) -> list[dict[str, Any]]:
    out = []
    for m in raw["meetings"]:
        path = HOME / "sections" / f"{m['id']}.json"
        if m["id"] in holdout or not path.exists():
            continue
        text = {p[0]: (p[1], p[2]) for p in m["proposals"]}
        for n, s in enumerate(json.loads(path.read_text("utf-8")), start=1):
            body = [f"({text[p][0]}) {text[p][1]}" for p in s["members"][:_MEMBERS] if p in text]
            out.append(
                {"key": f"{m['id']}#{n}", "meeting": m["id"], "title": s["title"], "body": body}
            )
    return out


def _render(s: dict[str, Any]) -> str:
    return f"제목: {s['title']}\n" + "\n".join(f"  - {b}" for b in s["body"])


def _schema(labels: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "pairs": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "a": {"type": "string", "enum": labels},
                        "grade": {"type": "string", "enum": _GRADES},
                        "reason": {"type": "string"},
                    },
                    "required": ["a", "grade", "reason"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["pairs"],
        "additionalProperties": False,
    }


async def _run(series_ids: list[str]) -> None:
    _OUT.mkdir(parents=True, exist_ok=True)
    holdout = set(json.loads((_SRC / "holdout-ops.json").read_text("utf-8"))["meetings"])
    luna, sol, gate = Codex("sm"), Codex("sol"), asyncio.Semaphore(3)
    for sid in series_ids:
        raw = _series(sid)
        order = [m["id"] for m in raw["meetings"]]
        secs = _sections(raw, holdout)
        vecs = _embed(tuple(f"passage: {s['title']}. " + " ".join(s["body"]) for s in secs))

        async def judge_b(
            i: int,
            secs: list[dict[str, Any]] = secs,
            order: list[str] = order,
            vecs: Any = vecs,
            sid: str = sid,
        ) -> list[dict[str, Any]]:
            b = secs[i]
            earlier = [
                j
                for j, a in enumerate(secs)
                if order.index(a["meeting"]) < order.index(b["meeting"])
            ]
            if not earlier:
                return []
            top = sorted(earlier, key=lambda j: -float(vecs[j] @ vecs[i]))[:_TOP]
            labels = [f"A{k}" for k in range(1, len(top) + 1)]
            human = f"B (뒤 회의)\n{_render(b)}\n\n" + "\n\n".join(
                f"{lab} (앞 회의)\n{_render(secs[j])}" for lab, j in zip(labels, top, strict=True)
            )
            step.set({"meeting": b["meeting"], "role": "hier", "step": "hierarchy"})
            outs = await asyncio.gather(
                luna.ask(prompt("hierarchy"), human, _schema(labels)),
                sonnet(prompt("hierarchy"), human, _schema(labels), gate),
                sol.ask(prompt("hierarchy"), human, _schema(labels)),
            )
            got = [
                {p["a"]: p["grade"] for p in (o or {}).get("pairs", []) if p.get("a") in labels}
                for o in outs
            ]
            rows = []
            for lab, j in zip(labels, top, strict=True):
                a = secs[j]
                lu, so, sl = (g.get(lab) for g in got)
                agreed = so if so is not None and so == sl else None
                parent = {"CHILD": a["key"], "PARENT": b["key"]}.get(agreed or "")
                rows.append(
                    {
                        "series": sid,
                        "a": a["key"],
                        "a_title": a["title"],
                        "b": b["key"],
                        "b_title": b["title"],
                        "luna": lu,
                        "sonnet": so,
                        "sol": sl,
                        "agreed": agreed,
                        "parent": parent,
                    }
                )
            return rows

        gate_b = asyncio.Semaphore(4)

        async def bounded(
            i: int, gate_b: asyncio.Semaphore = gate_b, judge_b: Any = judge_b
        ) -> list[dict[str, Any]]:
            async with gate_b:
                return await judge_b(i)

        rows = [
            r for rs in await asyncio.gather(*(bounded(i) for i in range(len(secs)))) for r in rs
        ]
        path = _OUT / f"{sid.replace(':', '_')}.jsonl"
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")
        agreed = [r for r in rows if r["agreed"]]
        hit = sum(1 for r in agreed if r["luna"] == r["agreed"])
        note(
            f"상하위 {sid}: 섹션 {len(secs)} · 쌍 {len(rows)} · 합의 {len(agreed)} · luna 일치 {hit}/{len(agreed)} → {path}"
        )


if __name__ == "__main__":
    main()
