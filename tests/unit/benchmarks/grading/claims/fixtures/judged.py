"""주장 판정을 끝까지 태우는 테스트의 작은 결과 폴더와 판정자 답입니다. 과금되지 않습니다.

회의 요약 자리는 기준 요약이 있는 작은 데이터셋이 필요해 임시 데이터셋 자리를 만듭니다 — 케이스는
`synthetic-meeting-proposal-cases-22/01-deploy-execution` 을 복사하고, 색인에 `decisions` 두 줄을 기준 요약으로 둡니다.
"""

import json
import shutil
from decimal import Decimal
from pathlib import Path
from typing import Any

from benchmarks.budget.ledger import Ledger
from benchmarks.budget.meter import Budget
from benchmarks.budget.pricing import load_pricing
from benchmarks.cassette.calls import RecordedCalls
from benchmarks.grading.claims.sampling import EVERY_CASE, ClaimSampling
from benchmarks.grading.run import GradingOutcome, grade_folder
from benchmarks.settings import DEFAULT_SETTINGS, load_settings
from tests.paths import DATASETS
from tests.unit.benchmarks.gateway import ToolRouteGateway
from tests.unit.benchmarks.grading.recorded import recorded_folder
from tests.unit.benchmarks.meeting.checks.rows import DECISION, cluster, row, summary

__all__ = [
    "CASE_ID",
    "SETTINGS",
    "TINY",
    "grade_recorded",
    "reference_answers",
    "summary_folder",
    "tiny_datasets",
]

SETTINGS = load_settings(DEFAULT_SETTINGS)
TINY = "tiny-meeting-summary-1"
CASE_ID = "01-deploy-execution"

_CARD = {
    "name": TINY,
    "unit": "case",
    "size": 1,
    "visibility": "full",
    "access": "public",
    "redistributable": True,
    "fetch": "테스트가 임시 자리에 만듭니다",
    "format": "json",
    "tier": "bronze",
    "license": "내부 합성",
    "source": "synthetic-meeting-proposal-cases-22 의 케이스 하나",
    "collected_by": "테스트",
}

_REFERENCE = ["GitHub Actions 는 스테이징에만 도입한다", "운영 배포는 다음 달에 한다"]


def tiny_datasets(tmp_path: Path) -> Path:
    root = tmp_path / "datasets"
    samples = root / "samples" / TINY
    samples.mkdir(parents=True)
    source = DATASETS / "samples" / "synthetic-meeting-proposal-cases-22" / f"{CASE_ID}.json"
    shutil.copy(source, samples / source.name)
    (root / "cards").mkdir()
    (root / "cards" / f"{TINY}.yaml").write_text(json.dumps(_CARD), encoding="utf-8")
    index = root / "index" / TINY
    index.mkdir(parents=True)
    line = {"unit_id": CASE_ID, "has_summary": True, "decisions": _REFERENCE}
    (index / "case.jsonl").write_text(json.dumps(line, ensure_ascii=False) + "\n", encoding="utf-8")
    return root


def summary_folder(tmp_path: Path, *, sentences: bool = True) -> Path:
    """요약 한 단락을 낸 회의 요약 기록입니다. `sentences` 가 거짓이면 문장 없는 빈 요약입니다."""
    result = summary([cluster(1, DECISION)], mentioned=(DECISION,))
    if not sentences:
        result["paragraphs"] = []
    recorded = row([], summary_result=result)
    return recorded_folder(tmp_path, "meeting_summary", TINY, [recorded])


def _claim(text: str, source: str, position: int) -> dict[str, object]:
    return {
        "text": text,
        "kind": "결정",
        "origins": [{"source_id": source, "positions": [position]}],
        "merge_reason": None,
    }


def _label(label: str, numbers: list[int]) -> dict[str, object]:
    return {
        "reason": "근거를 봤습니다",
        "status": "판정함",
        "label": label,
        "evidence_numbers": numbers,
    }


def reference_answers(
    coverage: str = "빠짐", *, candidate: bool = True
) -> dict[str, list[dict[str, Any]]]:
    """후보 주장 하나(인용이 뒷받침함)와 기준 주장 둘(전사 다른 곳이 뒷받침함·근거 없음), 유효 기준 주장 하나의
    포함 판정입니다. 부른 순서대로 답하므로, 후보 요약이 비면 `candidate` 를 거짓으로 줘 후보 몫을 뺍니다."""
    numbers = [1] if coverage != "빠짐" else []
    reference = {
        "claims": [_claim(_REFERENCE[0], "decisions", 1), _claim(_REFERENCE[1], "decisions", 2)],
        "empty_reason": None,
    }
    supported = [_label("전사 다른 곳이 뒷받침함", [1]), _label("근거 없음", [])]
    own = {"claims": [_claim("스테이징에만 도입한다", "paragraph-1", 1)], "empty_reason": None}
    return {
        "Judgment": [{"grade": 5, "fix_tag": "없음", "reason": "그대로 씁니다"}],
        "ClaimDecomposition": [own, reference] if candidate else [reference],
        "ClaimLabel": [_label("인용이 뒷받침함", [1]), *supported] if candidate else supported,
        "ClaimCoverage": [
            {
                "reason": "요약 문장을 봤습니다",
                "status": "판정함",
                "label": coverage,
                "sentence_numbers": numbers,
            }
        ],
    }


async def grade_recorded(
    tmp_path: Path,
    folder: Path,
    datasets: Path,
    gateway: ToolRouteGateway,
    claim_sampling: ClaimSampling | None = None,
) -> GradingOutcome:
    pricing = tmp_path / "pricing.yaml"
    model = SETTINGS.judge.model
    pricing.write_text(
        f"as_of: '2026-09-14'\nsource_url: https://example.test\nmodels:\n  {model}:\n"
        "    input_per_million: '1'\n    cached_input_per_million: '0.1'\n"
        "    output_per_million: '2'\n    cache_write_per_million: '1'\n",
        encoding="utf-8",
    )
    budget = Budget(Decimal(1), load_pricing(pricing), Ledger(tmp_path / "ledger.jsonl"))
    return await grade_folder(
        folder,
        datasets,
        settings=SETTINGS,
        budget=budget,
        calls=RecordedCalls(lambda: gateway),
        claim_sampling=claim_sampling or EVERY_CASE,
    )
