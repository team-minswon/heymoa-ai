from collections.abc import Sequence
from typing import Any, cast

import yaml
from langchain_core.language_models import BaseChatModel

from heymoa.application.dto.live_context import ClassificationResult, validate_snapshot
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.application.policies.nodes import Effort, NodeSpec
from heymoa.infrastructure.agent.live.classifier import LiveContextClassifier
from heymoa.infrastructure.agent.live.schema import RawModelOutput
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from tests.evaluation.live_context.matching import ActualUnit
from tests.evaluation.live_context.public_smoke import (
    FIXTURE,
    PUBLIC_FIXTURE,
    SMOKE_CASE_NAMES,
    PublicSmokeCase,
    load_public_smoke_cases,
    run_public_smoke,
)
from tests.unit.evaluation.live_context_quality_fixtures import result
from tests.unit.infrastructure.agent.live.test_golden import GoldenModel, GoldenTokenizer


def test_public_smoke는_핵심_동작과_과잉해석_반례를_고정합니다() -> None:
    cases = load_public_smoke_cases()

    assert (
        tuple(case.name for case in cases)
        == SMOKE_CASE_NAMES
        == (
            "dissent_and_issue_are_separate_units",
            "decision_creation",
            "omitted_subject",
            "numeric_correction",
            "added_condition",
            "retraction",
            "explicit_reaffirmation",
            "question_resolution",
            "next_agenda_question_resolution",
            "followup_question_does_not_resolve",
            "unadopted_proposal_is_not_decision",
            "unrealized_risk_is_not_issue",
            "unvalidated_hypothesis_is_not_insight",
            "non_durable_backchannel",
            "rationale_and_insight_are_separate_units",
            "four_facets_do_not_partially_resolve",
            "agenda_creation",
            "agenda_transition",
        )
    )
    assert tuple(
        tuple(unit.expected_operation for unit in case.expected_units) for case in cases
    ) == (
        ("CREATE",),
        ("CREATE",),
        ("CORRECT",),
        ("CORRECT",),
        ("AMEND",),
        ("RETRACT",),
        ("REAFFIRM",),
        ("RESOLVE",),
        ("RESOLVE",),
        ("CREATE",),
        (),
        (),
        (),
        (),
        ("CREATE",),
        ("CREATE", "CREATE", "CREATE", "CREATE"),
        ("CREATE",),
        (),
    )
    by_name = {case.name: case for case in cases}
    assert by_name["next_agenda_question_resolution"].expected_units[0].expected_kind == "AGENDA"
    assert tuple(
        unit.expected_kind
        for unit in by_name["four_facets_do_not_partially_resolve"].expected_units
    ) == (
        "STATUS_REPORT",
        "ISSUE",
        "AGENDA",
        "ACTION_ITEM",
    )
    assert by_name["agenda_creation"].expected_units[0].expected_kind == "AGENDA"
    assert "장애 회고" in by_name["agenda_creation"].snapshot.batch[0].text
    assert "다음 안건으로" in by_name["agenda_transition"].snapshot.batch[0].text
    assert cases[-1].require_empty


def test_public_smoke_snapshot과_기대값은_실제_classifier_입력으로_유효합니다() -> None:
    cases = load_public_smoke_cases()
    by_name = {case.name: case for case in cases}

    for case in cases:
        validate_snapshot(case.snapshot, TiktokenCodec())
    assert by_name["dissent_and_issue_are_separate_units"].expected_units[0].content_any == (
        ("runbook",),
    )
    assert by_name["omitted_subject"].expected_units[0].expected_target_ordinal == 1
    assert by_name["retraction"].expected_units[0].evidence_lines == frozenset({2})
    assert by_name["question_resolution"].question_answer_sets[0].target_ordinal == 2


def test_public_smoke의_모든_case는_dataset에_독립_snapshot으로_존재합니다() -> None:
    golden_raw = yaml.safe_load(FIXTURE.read_text(encoding="utf-8"))
    golden = {row["name"]: row for row in cast(list[dict[str, Any]], golden_raw["cases"])}
    public_raw = yaml.safe_load(PUBLIC_FIXTURE.read_text(encoding="utf-8"))
    rows = cast(list[dict[str, Any]], public_raw["cases"])
    sources = {row["name"]: row if "snapshot" in row else golden[row["sourceCase"]] for row in rows}
    source_batch = {
        name: tuple(item["text"] for item in row["snapshot"]["batch"])
        for name, row in sources.items()
    }

    cases = load_public_smoke_cases()

    assert set(SMOKE_CASE_NAMES) == source_batch.keys()
    assert {case.name: tuple(item.text for item in case.snapshot.batch) for case in cases} == {
        name: source_batch[name] for name in SMOKE_CASE_NAMES
    }


def test_public_smoke_manifest는_source와_기대값을_함께_고정합니다() -> None:
    raw = yaml.safe_load(PUBLIC_FIXTURE.read_text(encoding="utf-8"))
    rows = cast(list[dict[str, Any]], raw["cases"])

    assert raw.get("version") == 1
    assert tuple(row["name"] for row in rows) == SMOKE_CASE_NAMES
    for row in rows:
        assert ("sourceCase" in row) != ("snapshot" in row)
        assert bool(row.get("expectedUnits")) != bool(row.get("requireEmpty", False))


def test_public_smoke의_모든_case는_oracle_raw_output을_가집니다() -> None:
    golden_raw = yaml.safe_load(FIXTURE.read_text(encoding="utf-8"))
    golden = {row["name"]: row for row in cast(list[dict[str, Any]], golden_raw["cases"])}
    public_raw = yaml.safe_load(PUBLIC_FIXTURE.read_text(encoding="utf-8"))
    rows = cast(list[dict[str, Any]], public_raw["cases"])
    sources = (row if "snapshot" in row else golden[row["sourceCase"]] for row in rows)

    assert all("rawOutput" in source for source in sources)


async def test_public_smoke_oracle은_실제_resolver와_matcher를_모두_통과합니다() -> None:
    golden_raw = yaml.safe_load(FIXTURE.read_text(encoding="utf-8"))
    golden = {row["name"]: row for row in cast(list[dict[str, Any]], golden_raw["cases"])}
    public_raw = yaml.safe_load(PUBLIC_FIXTURE.read_text(encoding="utf-8"))
    rows = cast(list[dict[str, Any]], public_raw["cases"])
    raw_outputs = {
        row["name"]: (row if "snapshot" in row else golden[row["sourceCase"]])["rawOutput"]
        for row in rows
    }
    policy = ClassificationPolicy()

    async def classify(case: PublicSmokeCase) -> ClassificationResult:
        model = GoldenModel(RawModelOutput.model_validate(raw_outputs[case.name]))
        classifier = LiveContextClassifier(
            cast(BaseChatModel, model),
            StaticPrompts({policy.prompt: "public smoke oracle prompt"}),
            GoldenTokenizer(),
            policy,
            NodeSpec(model="oracle-model", effort=Effort.LOW, prompt=policy.prompt),
        )
        return await classifier.classify(case.snapshot, run_key="0K9GVJT2C4Q2E")

    async def judge(
        inputs: Sequence[tuple[PublicSmokeCase, Sequence[ActualUnit]]],
    ) -> tuple[str, ...]:
        return tuple(case.name for case, _ in inputs)

    batch = await run_public_smoke(load_public_smoke_cases(), classify, judge)

    assert batch.failures == ()
    assert batch.judged == SMOKE_CASE_NAMES


async def test_public_smoke는_case_품질_실패_뒤에도_나머지_case와_judge를_실행합니다() -> None:
    all_cases = load_public_smoke_cases()
    cases = (all_cases[0], all_cases[-1])

    async def classify(_: PublicSmokeCase) -> ClassificationResult:
        return result(())

    async def judge(
        inputs: Sequence[tuple[PublicSmokeCase, Sequence[ActualUnit]]],
    ) -> tuple[str, ...]:
        return tuple(case.name for case, _ in inputs)

    batch = await run_public_smoke(cases, classify, judge)

    assert tuple(evaluation.case.name for evaluation in batch.evaluations) == (
        "dissent_and_issue_are_separate_units",
        "agenda_transition",
    )
    assert batch.judged == (
        "dissent_and_issue_are_separate_units",
        "agenda_transition",
    )
    assert len(batch.failures) == 1
    assert "dissent_and_issue_are_separate_units" in batch.failures[0]


async def test_public_smoke는_case_호출_예외를_격리하고_뒤_case를_judge합니다() -> None:
    all_cases = load_public_smoke_cases()
    cases = (all_cases[0], all_cases[-1])

    async def classify(case: PublicSmokeCase) -> ClassificationResult:
        if case is cases[0]:
            raise RuntimeError("provider disconnected")
        return result(())

    async def judge(
        inputs: Sequence[tuple[PublicSmokeCase, Sequence[ActualUnit]]],
    ) -> tuple[str, ...]:
        return tuple(case.name for case, _ in inputs)

    batch = await run_public_smoke(cases, classify, judge)

    assert tuple(evaluation.case.name for evaluation in batch.evaluations) == ("agenda_transition",)
    assert batch.judged == ("agenda_transition",)
    assert len(batch.failures) == 1
    assert "dissent_and_issue_are_separate_units" in batch.failures[0]
    assert "RuntimeError" in batch.failures[0]


async def test_public_smoke는_judge_예외에도_matcher_결과를_보존합니다() -> None:
    case = load_public_smoke_cases()[-1]

    async def classify(_: PublicSmokeCase) -> ClassificationResult:
        return result(())

    async def judge(_: Sequence[tuple[PublicSmokeCase, Sequence[ActualUnit]]]) -> None:
        raise ValueError("calibration failed")

    batch = await run_public_smoke((case,), classify, judge)

    assert tuple(item.case.name for item in batch.evaluations) == ("agenda_transition",)
    assert batch.judged is None
    assert batch.failures == ("judge: ValueError",)
