"""실시간 폴더의 정답 단위 대조만 돌립니다(구독 판정자, 과금 없음). usage: units_only.py <folder> <datasets>"""
import asyncio, os, sys
from pathlib import Path
sys.path.insert(0, os.getcwd())
from benchmarks.cli import DEFAULT_SETTINGS
from benchmarks.settings import load_settings
from benchmarks.grading.execution.context import load_graded
from benchmarks.grading.models.families import SubscriptionFamilies
from benchmarks.grading.units.gold import load_gold
from benchmarks.grading.units.layer import match_folder_units

async def main(folder: Path, datasets: Path) -> None:
    settings = load_settings(DEFAULT_SETTINGS)
    graded = load_graded(folder, datasets, settings.grading)
    gold = load_gold(graded.experiment.dataset, datasets)
    families = SubscriptionFamilies(settings.unit_judges, "live-units-grade")
    print(await match_folder_units(folder, gold, graded.ok_rows(), graded.cases, families.ask))

asyncio.run(main(Path(sys.argv[1]), Path(sys.argv[2])))
