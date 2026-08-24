from collections.abc import Sequence

from heymoa.application.dto.live_context import ClassificationResult
from tests.evaluation.live_context.matching import ActualUnit
from tests.evaluation.live_context.public_smoke import (
    PublicSmokeCase,
    load_public_smoke_cases,
    run_public_smoke,
)
from tests.evaluation.live_context.public_smoke_observer import PublicSmokeClassifierObserver
from tests.evaluation.live_context.public_smoke_reporting import public_smoke_report
from tests.unit.evaluation.live_context_quality_fixtures import result


async def test_public_smoke_report는_재현에_필요한_버전과_실패를_한_결과로_남깁니다() -> None:
    cases = (load_public_smoke_cases()[0], load_public_smoke_cases()[-1])

    async def classify(case: PublicSmokeCase) -> ClassificationResult:
        if case is cases[0]:
            raise RuntimeError("provider disconnected")
        return result(())

    async def judge(
        _: Sequence[tuple[PublicSmokeCase, Sequence[ActualUnit]]],
    ) -> tuple[str, ...]:
        return ("judged",)

    batch = await run_public_smoke(cases, classify, judge)
    report = public_smoke_report(
        batch,
        classifier_calls={
            cases[0].name: {"outcome": "error", "modelMs": 50},
            cases[1].name: {"outcome": "ok", "modelMs": 100},
        },
        judge_report={"model": "judge-model"},
    )

    assert report == {
        "reportVersion": 1,
        "datasetVersion": 1,
        "datasetFiles": {
            "cases.yml": "5bbf647162e437647e4ca451afe51737b4c5995f583838c870405ba651bc0ecd",
            "public_smoke.yml": "2b47edaa0786e7d8ce6ae674dbf99b19bdc7166064925b905aae0ec53b032e07",
        },
        "requestedCaseIds": [cases[0].name, cases[1].name],
        "completedCaseIds": [cases[1].name],
        "matcherPassed": False,
        "evaluationPassed": False,
        "classifierCalls": {
            cases[0].name: {"outcome": "error", "modelMs": 50},
            cases[1].name: {"outcome": "ok", "modelMs": 100},
        },
        "cases": {
            cases[1].name: {
                "classifier": {
                    "modelVersion": "gpt-5.6-luna/low",
                    "promptVersion": "sha256:" + "3" * 64,
                    "tokenizerVersion": "tiktoken:0.13.0:o200k_base",
                    "shortlistVersion": "v1",
                },
                "counts": {
                    "rawDeltas": 0,
                    "semanticUnits": 0,
                    "emitted": 0,
                    "expected": 0,
                    "matched": 0,
                },
                "saturation": {"rawDelta": False, "semanticUnit": False},
                "emittedUnits": [],
                "failures": [],
            }
        },
        "judge": {"model": "judge-model"},
        "failures": [f"{cases[0].name}: RuntimeError"],
    }


def test_public_smoke_observer는_case별_시간_token과_provider_id를_보존합니다() -> None:
    observer = PublicSmokeClassifierObserver()

    observer.completed(
        run_key="smoke_case-ok",
        model_version="gpt-5.6-luna/low",
        model_ms=1250,
        usage={
            "input_tokens": 100,
            "input_token_details": {"cache_read": 40, "cache_creation": 5},
            "output_tokens": 20,
            "output_token_details": {"reasoning": 8},
        },
        provider_request_id="resp_1",
    )
    observer.failed(
        run_key="smoke_case-error",
        model_version="gpt-5.6-luna/low",
        model_ms=300,
        error=TimeoutError("private"),
    )

    assert observer.report() == {
        "case-error": {
            "modelVersion": "gpt-5.6-luna/low",
            "modelMs": 300,
            "inputTokens": 0,
            "cacheReadTokens": 0,
            "cacheWriteTokens": 0,
            "reasoningTokens": 0,
            "outputTokens": 0,
            "providerRequestId": None,
            "outcome": "error",
            "errorType": "TimeoutError",
        },
        "case-ok": {
            "modelVersion": "gpt-5.6-luna/low",
            "modelMs": 1250,
            "inputTokens": 100,
            "cacheReadTokens": 40,
            "cacheWriteTokens": 5,
            "reasoningTokens": 8,
            "outputTokens": 20,
            "providerRequestId": "resp_1",
            "outcome": "ok",
            "errorType": None,
        },
    }


async def test_public_smoke_report는_완료_case의_호출계측이_빠지면_통과시키지_않습니다() -> None:
    case = load_public_smoke_cases()[-1]

    async def classify(_: PublicSmokeCase) -> ClassificationResult:
        return result(())

    async def judge(
        _: Sequence[tuple[PublicSmokeCase, Sequence[ActualUnit]]],
    ) -> tuple[str, ...]:
        return ("judged",)

    batch = await run_public_smoke((case,), classify, judge)
    report = public_smoke_report(batch, classifier_calls={}, judge_report={"model": "judge"})

    assert report["matcherPassed"] is True
    assert report["evaluationPassed"] is False
    assert report["failures"] == [f"report: classifier call이 없습니다: {case.name}"]
