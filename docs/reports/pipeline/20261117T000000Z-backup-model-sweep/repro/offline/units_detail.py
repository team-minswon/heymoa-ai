"""units_only 와 같은 대조를 돌리고 단위·명제별 판정을 펼쳐 남깁니다. usage: units_detail.py <folder> <datasets> <out.jsonl>"""
import asyncio, json, os, sys
from pathlib import Path
sys.path.insert(0, os.getcwd())
from benchmarks.cli import DEFAULT_SETTINGS
from benchmarks.settings import load_settings
from benchmarks.grading.execution.context import load_graded
from benchmarks.grading.models.families import SubscriptionFamilies
from benchmarks.grading.units.gold import load_gold
from benchmarks.grading.units import layer
from benchmarks.grading.units.matching import match_meeting


async def one(ask, prompts, row, session, gold):
    heads = layer._heads(row)
    try:
        units, faiths = await match_meeting(ask, prompts, heads, session, gold.by_meeting[row["case_id"]])
    except Exception as e:  # noqa: BLE001
        return {"condition": row["condition"], "case_id": row["case_id"], "error": type(e).__name__}
    by_id = {str(h.get("proposal_id") or h.get("id")): h for h in heads}
    return {
        "condition": row["condition"], "case_id": row["case_id"],
        "units": [{"content": u.gold.content, "kind": u.gold.kind, "weight": u.gold.weight, "agreed": u.gold.agreed,
                   "core": u.gold.is_core, "verdict": u.verdict.name if u.verdict else None} for u in units],
        "proposals": [{"content": (by_id.get(f.proposal_id) or {}).get("content"), "kind": (by_id.get(f.proposal_id) or {}).get("kind"),
                       "wrong": f.is_wrong, "verdicts": {str(k): v for k, v in f.verdicts.items()}} for f in faiths],
    }


async def main(folder: Path, datasets: Path, out: Path) -> None:
    settings = load_settings(DEFAULT_SETTINGS)
    graded = load_graded(folder, datasets, settings.grading)
    gold = load_gold(graded.experiment.dataset, datasets)
    ask = SubscriptionFamilies(settings.unit_judges, "live-units-detail").ask
    prompts = layer._prompts()
    rows = [r for r in graded.ok_rows() if r["case_id"] in gold.by_meeting]
    lines = await asyncio.gather(*(one(ask, prompts, r, graded.cases[r["case_id"]], gold) for r in rows))
    out.write_text("".join(json.dumps(l, ensure_ascii=False) + "\n" for l in lines), encoding="utf-8")
    print(out, len(lines))

asyncio.run(main(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])))
