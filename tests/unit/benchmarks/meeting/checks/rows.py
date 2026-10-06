"""규칙 층 테스트가 쓰는 기록 줄입니다. 모양은 `MeetingAdapter` 가 쓰는 JSON 과 같습니다.

케이스는 `synthetic-meeting-proposal-cases-22/01-deploy-execution` 입니다 — 결정 `DECISION` 하나와
그 실행 할 일 `ACTION`, 무관한 할 일 `RECEIPT` 과 발화 다섯입니다.
"""

from typing import Any

from benchmarks.grading.rule_checks import RuleCheck, Verdict
from benchmarks.meeting.cases import MeetingCase, load_cases
from benchmarks.meeting.checks import MeetingRule
from tests.paths import DATASETS

__all__ = [
    "ACTION",
    "CASE",
    "DECISION",
    "OUTSIDE",
    "RECEIPT",
    "SAID_ACTION",
    "SAID_DECISION",
    "failed",
    "relation",
    "row",
    "section",
    "summary",
    "verdict_of",
]

_FOLDER = DATASETS / "samples" / "synthetic-meeting-proposal-cases-22"
CASE: MeetingCase = load_cases(_FOLDER)["01-deploy-execution"]

DECISION = "0000000HQE9DS"
ACTION = "0000000HQE9DT"
RECEIPT = "0000000HQE9DV"
SAID_DECISION = "0000000HQE8EH"
SAID_ACTION = "0000000HQE8EJ"
OUTSIDE = "0000000ZZZZZZ"
"""입력에 없는 발화·명제 id 입니다."""


def _reference(proposal: str, revision: int = 1) -> dict[str, Any]:
    return {"id": proposal, "revision": revision}


def relation(
    source: str = DECISION,
    target: str = ACTION,
    *,
    kind: str = "EXECUTES",
    judgment: str = "PROPOSED",
    citations: tuple[str, ...] = (SAID_ACTION,),
    revision: int = 1,
    definition_version: int = 1,
) -> dict[str, Any]:
    return {
        "source": _reference(source, revision),
        "target": _reference(target),
        "kind": kind,
        "judgment": judgment,
        "reason": "이유",
        "citations": list(citations),
        "label": "라벨",
        "definition_version": definition_version,
    }


def section(ordinal: int, *members: str, agenda: str | None = None) -> dict[str, Any]:
    return {
        "ordinal": ordinal,
        "title": f"안건 {ordinal}",
        "agenda": _reference(agenda) if agenda else None,
        "members": [_reference(m) for m in (*((agenda,) if agenda else ()), *members)],
        "description": [],
        "conclusions": [],
        "open_items": [],
    }


def summary(
    sections: list[dict[str, Any]],
    mentioned: tuple[str, ...] = (),
    headline: str | None = None,
) -> dict[str, Any]:
    """`mentioned` 를 가리키는 설명 문장 하나를 첫 안건에 둡니다."""
    if mentioned:
        sentence = {"text": "문장", "proposals": [_reference(m) for m in mentioned]}
        sections = [sections[0] | {"description": [sentence]}, *sections[1:]]
    return {"headline": headline, "decisions": [], "sections": sections}


def row(
    relations: list[dict[str, Any]] | None = None,
    *,
    summary_result: dict[str, Any] | None = None,
) -> dict[str, Any]:
    regions: dict[str, Any] = {}
    if relations is not None:
        regions["RELATIONS"] = {"result": {"contexts": [], "relations": relations}}
    if summary_result is not None:
        regions["SUMMARY"] = {"result": summary_result}
    return {"case_id": "01-deploy-execution", "ok": True, "regions": regions}


def failed(region: str) -> dict[str, Any]:
    failure = {"code": "GENERATION_FAILED", "detail": "영역을 생성하지 못했습니다."}
    return {
        "case_id": "01-deploy-execution",
        "ok": False,
        "regions": {region: {"failure": failure}},
    }


def verdict_of(checks: tuple[RuleCheck, ...], rule: MeetingRule, unit: str) -> Verdict:
    """그 규칙·단위의 판정 하나입니다. 없거나 둘 이상이면 테스트가 틀린 것입니다."""
    (found,) = [check.verdict for check in checks if check.rule is rule and check.unit == unit]
    return found
