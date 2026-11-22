"""실시간 정답 대조(cover·faith)의 판정 입력과 두 계열 답을 캐시에서만 읽어 jsonl 로 남깁니다. 호출·과금 없음, 결과 폴더를 건드리지 않음.

usage (heymoa-ai-exp-model-sweep 에서): uv run python <this> <out.jsonl> <folder>...
"""
import asyncio, json, os, sys
from pathlib import Path
sys.path.insert(0, os.getcwd())
from benchmarks.cli import DEFAULT_SETTINGS
from benchmarks.settings import load_settings
from benchmarks.grading.execution.context import load_graded
from benchmarks.grading.models.families import SubscriptionFamilies, Family
from benchmarks.grading.units.gold import load_gold
from benchmarks.grading.units import layer
from benchmarks.grading.units.matching import match_meeting
from benchmarks.meeting_links.cache import fingerprint

DS = Path("/home/min/Projects/HeyMoa/fr-datasets")


async def main(out, folders):
    s = load_settings(DEFAULT_SETTINGS)
    fam = SubscriptionFamilies(s.unit_judges, "live-units-grade")
    st = s.unit_judges
    f = open(out, "w")
    for folder in map(Path, folders):
        graded = load_graded(folder, DS, s.grading)
        gold = load_gold(graded.experiment.dataset, DS)
        prompts = layer._prompts()
        for row in graded.ok_rows():
            if row["case_id"] not in gold.by_meeting: continue

            async def ask(family, system, human, schema, row=row):
                model = f"{st.sol_model}/{st.sol_effort}" if family is Family.SOL else st.sonnet_model
                got = fam._cache.get(fingerprint(family.value, model, system, human, schema))
                kind = "faith" if "faiths" in schema["properties"] else "cover"
                f.write(json.dumps({"folder": folder.name, "condition": row["condition"], "case_id": row["case_id"], "kind": kind,
                                    "family": family.value, "human": human, "answer": got}, ensure_ascii=False) + "\n")
                return got
            await match_meeting(ask, prompts, layer._heads(row), graded.cases[row["case_id"]], gold.by_meeting[row["case_id"]])
        print(folder.name, flush=True)


asyncio.run(main(sys.argv[1], sys.argv[2:]))
