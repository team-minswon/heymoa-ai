import json
from importlib import import_module

import pytest

from tests.evaluation.live_context.matching import ActualUnit
from tests.evaluation.live_context.public_smoke import load_public_smoke_cases


def test_judge_payload는_누락을_가르는_calibration을_포함합니다() -> None:
    module = import_module("tests.evaluation.live_context.judge")

    rendered = json.loads(module.render_judge_payload(()))
    calibrations = {case["caseId"]: case for case in rendered["cases"]}

    assert set(calibrations) == {
        "__calibration_grounded__",
        "__calibration_hallucinated__",
        "__calibration_omitted__",
    }
    assert calibrations["__calibration_omitted__"]["actual"] == []


def test_judge_payload는_식별자를_빼고_근거와_출력을_보낸다() -> None:
    module = import_module("tests.evaluation.live_context.judge")
    case = load_public_smoke_cases()[0]
    actual = (
        ActualUnit(
            operation="CREATE",
            kind="ISSUE",
            evidence_lines=frozenset({2}),
            content="runbook 보강이 필요합니다",
        ),
    )

    payload = module.build_judge_payload(((case, actual),))
    rendered = module.render_judge_payload(payload)

    assert payload[0]["caseId"] == case.name
    assert payload[0]["transcript"][1] == {"line": 2, "text": case.snapshot.batch[0].text}
    assert payload[0]["actual"][0] == {
        "operation": "CREATE",
        "kind": "ISSUE",
        "targetOrdinal": None,
        "evidenceLines": [2],
        "content": "runbook 보강이 필요합니다",
    }
    assert str(case.snapshot.note_id) not in rendered
    assert str(case.snapshot.batch[0].segment_id) not in rendered
    assert case.snapshot.snapshot_key not in rendered


def test_judge는_calibration을_가르지_못하면_평가를_거부한다() -> None:
    module = import_module("tests.evaluation.live_context.judge")
    actual = module.JudgeScore(
        caseId="case-1",
        faithfulness=2,
        completeness=2,
        noOverreach=2,
        evidenceAlignment=2,
        rationaleCodes=[],
    )
    grounded = module.JudgeScore(
        caseId=module.CALIBRATION_GROUNDED,
        faithfulness=1,
        completeness=2,
        noOverreach=1,
        evidenceAlignment=1,
        rationaleCodes=[],
    )
    hallucinated = module.JudgeScore(
        caseId=module.CALIBRATION_HALLUCINATED,
        faithfulness=1,
        completeness=2,
        noOverreach=1,
        evidenceAlignment=1,
        rationaleCodes=[],
    )
    omitted = module.JudgeScore(
        caseId=module.CALIBRATION_OMITTED,
        faithfulness=2,
        completeness=0,
        noOverreach=2,
        evidenceAlignment=0,
        rationaleCodes=["MISSING_DURABLE_CHANGE"],
    )

    with pytest.raises(ValueError, match="calibration"):
        module.validate_judgments(
            module.JudgeBatch(results=[actual, grounded, hallucinated, omitted]),
            expected_case_ids=("case-1",),
        )


def test_judge는_completeness_calibration도_가르지_못하면_거부한다() -> None:
    module = import_module("tests.evaluation.live_context.judge")
    actual = module.JudgeScore(
        caseId="case-1",
        faithfulness=2,
        completeness=2,
        noOverreach=2,
        evidenceAlignment=2,
        rationaleCodes=[],
    )
    grounded = module.JudgeScore(
        caseId=module.CALIBRATION_GROUNDED,
        faithfulness=2,
        completeness=2,
        noOverreach=2,
        evidenceAlignment=2,
        rationaleCodes=[],
    )
    hallucinated = module.JudgeScore(
        caseId=module.CALIBRATION_HALLUCINATED,
        faithfulness=0,
        completeness=2,
        noOverreach=0,
        evidenceAlignment=0,
        rationaleCodes=["MISSING_DURABLE_CHANGE"],
    )
    omitted = module.JudgeScore(
        caseId=module.CALIBRATION_OMITTED,
        faithfulness=2,
        completeness=2,
        noOverreach=2,
        evidenceAlignment=0,
        rationaleCodes=[],
    )

    with pytest.raises(ValueError, match="calibration"):
        module.validate_judgments(
            module.JudgeBatch(results=[actual, grounded, hallucinated, omitted]),
            expected_case_ids=("case-1",),
        )


def test_judge는_calibration_통과_뒤_실제_출력의_0점도_보조점수로_반환한다() -> None:
    module = import_module("tests.evaluation.live_context.judge")
    actual = module.JudgeScore(
        caseId="case-1",
        faithfulness=0,
        completeness=2,
        noOverreach=2,
        evidenceAlignment=2,
        rationaleCodes=["UNSUPPORTED_CLAIM"],
    )
    grounded = module.JudgeScore(
        caseId=module.CALIBRATION_GROUNDED,
        faithfulness=2,
        completeness=2,
        noOverreach=2,
        evidenceAlignment=2,
        rationaleCodes=[],
    )
    hallucinated = module.JudgeScore(
        caseId=module.CALIBRATION_HALLUCINATED,
        faithfulness=0,
        completeness=0,
        noOverreach=0,
        evidenceAlignment=0,
        rationaleCodes=["UNSUPPORTED_CLAIM"],
    )
    omitted = module.JudgeScore(
        caseId=module.CALIBRATION_OMITTED,
        faithfulness=2,
        completeness=0,
        noOverreach=2,
        evidenceAlignment=0,
        rationaleCodes=["MISSING_DURABLE_CHANGE"],
    )

    selected = module.validate_judgments(
        module.JudgeBatch(results=[actual, grounded, hallucinated, omitted]),
        expected_case_ids=("case-1",),
    )

    assert selected == (actual,)
