"""앵커 후보 선별과 두 주석 모델의 클라이언트입니다. 주석 모델은 게이트웨이 대역이라 돈이 안 듭니다."""

from decimal import Decimal
from pathlib import Path
from typing import Any

from benchmarks.budget.ledger import Ledger
from benchmarks.budget.meter import Budget, Meter
from benchmarks.budget.pricing import load_pricing
from benchmarks.experiment.definition import Experiment
from benchmarks.grading.models.rubric import load_rubric, load_scale
from benchmarks.grading.run import Graded
from benchmarks.review.annotation import AnnotationInput, annotate_anchor, load_annotation_prompt
from benchmarks.review.annotators import open_annotators
from benchmarks.review.candidates import select_anchor_candidates
from benchmarks.settings import DEFAULT_SETTINGS, load_settings
from tests.unit.benchmarks.gateway import ToolCallGateway
from tests.unit.benchmarks.meeting.checks import rows as meeting

SETTINGS = load_settings(DEFAULT_SETTINGS)
MODELS = ("openai/gpt-x", "anthropic/claude-x")
"""이름에 codex 가 들어가면 클라이언트가 Responses API 로 나가 Chat Completions 대역이 못 받습니다."""

SURE = {"reason": "[1] 이 결정을 그대로 뒷받침합니다.", "fix_tag": "없음", "grade": 5}
PROMPT = load_annotation_prompt(load_rubric("meeting-summary"), load_scale())
UNIT = AnnotationInput("a", "01-deploy-execution", "sentence-1-1", (("산출", "문장"),))
EXPERIMENT = Experiment.model_validate(
    {
        "name": "summary-probe",
        "kind": "probe",
        "workflow": "meeting_summary",
        "variable": "prompt",
        "dataset": "synthetic-meeting-proposal-cases-22",
        "conditions": [{"name": "a"}, {"name": "b"}],
    }
)


def _graded(tmp_path: Path, *conditions: str) -> Graded:
    result = meeting.summary(
        [meeting.section(1, meeting.DECISION, meeting.ACTION)],
        mentioned=(meeting.DECISION,),
        headline="배포 일정",
    )
    rows = tuple(
        meeting.row(summary_result=result) | {"condition": condition} for condition in conditions
    )
    cases: dict[str, Any] = {"01-deploy-execution": meeting.CASE}
    return Graded(tmp_path, EXPERIMENT, 1, cases, rows, SETTINGS.grading)


def test_앵커_후보는_조건_케이스_단위_순으로_설정한_수만큼이다(tmp_path: Path) -> None:
    picked = select_anchor_candidates(_graded(tmp_path, "b", "a"), 3)
    assert [(unit.condition, unit.unit_id) for unit in picked] == [
        ("a", "headline"),
        ("a", "sentence-1-1"),
        ("b", "headline"),
    ]


def test_회의_자리의_앵커_후보는_판정자가_보는_산출을_싣는다(tmp_path: Path) -> None:
    _, unit = select_anchor_candidates(_graded(tmp_path, "a"), 2)
    assert dict(unit.sections)["산출"].startswith("[안건 1")


def _counting() -> tuple[list[ToolCallGateway], Any]:
    made: list[ToolCallGateway] = []

    def gateway() -> ToolCallGateway:
        made.append(ToolCallGateway(SURE))
        return made[-1]

    return made, gateway


async def test_주석_모델_둘은_따로_세운_클라이언트로_나간다(tmp_path: Path) -> None:
    made, gateway = _counting()
    meter = Meter("probe:verify", 1, None)
    async with open_annotators(
        MODELS, folder=tmp_path, timeout_seconds=5.0, meter=meter, gateway=gateway
    ) as annotators:
        await annotate_anchor(UNIT, PROMPT, annotators)
    assert [each.calls for each in made] == [1, 1]


def _budget(tmp_path: Path) -> Budget:
    rates = "".join(
        f"  {model}:\n    input_per_million: '1'\n    cached_input_per_million: '0.1'\n"
        f"    output_per_million: '2'\n    cache_write_per_million: '1'\n"
        for model in MODELS
    )
    pricing = tmp_path / "pricing.yaml"
    pricing.write_text(
        f"as_of: '2026-09-14'\nsource_url: https://example.test/pricing\nmodels:\n{rates}",
        encoding="utf-8",
    )
    return Budget(Decimal("1"), load_pricing(pricing), Ledger(tmp_path / "ledger.jsonl"))


async def test_주석_호출은_검증_예산의_원장에_적힌다(tmp_path: Path) -> None:
    budget = _budget(tmp_path)
    meter = Meter("probe:verify", 1, budget)
    _, gateway = _counting()
    async with open_annotators(
        MODELS, folder=tmp_path, timeout_seconds=5.0, meter=meter, gateway=gateway
    ) as annotators:
        await annotate_anchor(UNIT, PROMPT, annotators)
    assert budget.ledger.spent_by("probe:verify") > 0
