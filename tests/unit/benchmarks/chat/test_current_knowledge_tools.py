"""옛 도구로 적힌 승인 지식 기대를 지금 도구의 실행 기록으로 만족할 수 있는지 확인합니다."""

from dataclasses import asdict
from pathlib import Path
from typing import Any

import httpx
import pytest

from benchmarks.chat.cases import load_cases
from benchmarks.chat.checks import check_case
from benchmarks.chat.expectations import HopExpectation, load_expectations
from benchmarks.chat.run import TurnRun
from benchmarks.chat.runtime.doubles import ServedRequest, context_transport
from benchmarks.grading.rule_checks import Verdict

_SAMPLES = Path("datasets/samples")
_HOPS = _SAMPLES / "synthetic-knowledge-hop-cases-24"
_CHAINS = _SAMPLES / "synthetic-tool-chain-cases-24"
_RELATIONS = "workspace.knowledge_relations"


def _hop_cases() -> dict[str, HopExpectation]:
    return {
        name: each
        for name, each in load_expectations(_HOPS).items()
        if isinstance(each, HopExpectation) and each.traversals
    }


def _row(run: TurnRun) -> dict[str, Any]:
    return {"turns": [asdict(run)]}


def _relation_reads(name: str, expectation: HopExpectation, **changed: str) -> list[ServedRequest]:
    case = load_cases(_HOPS)[name]
    served: list[ServedRequest] = []
    transport = context_transport(case, served, line_interval_ms=1000)
    with httpx.Client(transport=transport, base_url="http://server") as client:
        for traversal in expectation.traversals:
            params: dict[str, Any] = {
                "itemIds": list(traversal.frontiers[0]),
                "direction": traversal.direction,
                "hops": str(len(traversal.frontiers)),
                "currentOnly": "false",
            }
            path = f"/internal/v2/projects/{case.project_ids[0]}/query/knowledge-relations"
            client.get(path, params=params | changed)
    return served


@pytest.mark.parametrize("name", sorted(_hop_cases()))
def test_관계_탐색_기대는_다중_홉_조회_하나로_만족된다(name: str) -> None:
    expectation = _hop_cases()[name]
    run = TurnRun("답", [], [], None, [], requests=_relation_reads(name, expectation))

    verdict = check_case(_row(run), expectation)

    assert verdict.verdict is Verdict.SATISFIED, verdict.violations


def test_다중_홉_조회가_덜_내려가면_위반이다() -> None:
    expectation = _hop_cases()["chain2-pricing"]
    reads = _relation_reads("chain2-pricing", expectation, hops="1")

    verdict = check_case(_row(TurnRun("답", [], [], None, [], requests=reads)), expectation)

    assert verdict.verdict is Verdict.VIOLATION


@pytest.mark.parametrize("name", ["knowledge-cache-chain", "knowledge-payguard-chain"])
@pytest.mark.parametrize(("hops", "verdict"), [(1, Verdict.SATISFIED), (2, Verdict.VIOLATION)])
def test_옛_관계_조회_기대는_지금_도구와_인자로_대조한다(
    name: str, hops: int, verdict: Verdict
) -> None:
    run = TurnRun(
        "답",
        ["project.knowledge_list", "project.knowledge_detail", _RELATIONS],
        [],
        None,
        [],
        {
            "project.knowledge_list": [{"project": "P1", "after_item_id": "0000000000301"}],
            "project.knowledge_detail": [{"project": "P1", "item": "K2"}],
            _RELATIONS: [{"project": "P1", "items": ["K2"], "hops": hops}],
        },
    )

    checked = check_case(_row(run), load_expectations(_CHAINS)[name])

    assert (checked.verdict, checked.unapplied) == (verdict, ("project.knowledge_list.after",))
