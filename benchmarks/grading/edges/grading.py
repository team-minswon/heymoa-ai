"""간선을 판정 단위로 옮기고, 판정자를 동시에 부르고, 등급을 파일에 쌓습니다.

등급은 줄마다 한 간선이라 끊겼다 다시 돌려도 판정한 간선은 다시 부르지 않습니다. 실패한 간선은
실패로 적되 다음 실행이 다시 부릅니다.
"""

import asyncio
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol

from benchmarks.grading.edges.edges import Edge
from benchmarks.grading.models.judge import Subject, render_grades
from benchmarks.grading.models.rubric import FixTag, Judgment, Rubric, Scale
from benchmarks.grading.subjects import PROPOSAL_KIND_LABELS
from heymoa.application.policies.relations import RelationRule
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["GradeStore", "Grader", "grade_all", "render_edge_system", "to_subject"]


# 판정자 모양과 등급 파일은 `grade_all` 한 곳이 같이 써서 한 파일에 둡니다.
class Grader(Protocol):
    """판정 단위 하나에 등급을 매기는 판정자입니다. `Judge`·`CodexJudge` 가 이 모양입니다."""

    async def grade(self, subject: Subject) -> Judgment: ...


def render_edge_system(rubric: Rubric, scale: Scale) -> str:
    """간선 판정자 지시입니다. 등급의 뜻·기준선 뒤에 간선을 읽는 법을 붙입니다.

    도착 명제의 근거 발화는 싣지 않으므로, 두 명제 본문은 받아들이고 관계만 보라고 못 박습니다.
    이 말이 없으면 판정자가 도착 명제의 근거가 없다고 등급을 내립니다.
    """
    return (
        f"{render_grades(rubric, scale)}\n\n"
        "## 답하는 법\n"
        "두 명제의 본문은 회의에서 나온 것으로 받아들이고, 적힌 관계가 적힌 방향으로 성립하는지만 "
        "봅니다. 근거 발화는 두 명제 가운데 하나의 것이고 다른 명제의 근거는 싣지 않았습니다. "
        "근거가 안 실렸다는 이유로 등급을 내리지 않습니다. 관계는 출발 명제가 도착 명제에 대해 "
        "하는 일입니다. 출발과 도착을 바꿔 읽지 않습니다 — 반대 방향으로만 성립하거나 두 명제의 "
        "종류가 그 관계가 받는 출발·도착 종류와 어긋나면 방향이 틀린 것입니다. 관계의 뜻·성립·성립하지 않음 문장이 "
        f"기준입니다. 등급 하나, 고칠 곳 태그 하나({'·'.join(tag.value for tag in FixTag)}), "
        "이유를 냅니다. 5 면 태그는 없음, 관계 종류나 방향이 틀렸으면 종류, 도착 명제가 틀렸으면 "
        "대상입니다. 이유는 한국어 한 문장입니다."
    )


def to_subject(unit_id: str, edge: Edge, rules: Mapping[str, RelationRule]) -> Subject:
    """간선 하나를 판정 단위로 옮깁니다. 관계 기준 문장은 제품 판정자가 받는 `relations.yml` 그대로입니다."""
    rule = rules[edge.relation]
    context = (
        f"## 관계 {edge.relation}\n"
        f"뜻: {rule.definition}\n"
        f"성립: {rule.holds}\n"
        f"성립하지 않음: {rule.not_holds} {rule.counter_example}\n"
        f"출발 명제 종류: {_labels(rule.sources)}\n"
        f"도착 명제 종류: {_labels(rule.targets)}\n\n"
        f"## 근거 발화\n{edge.utterance}"
    )
    output = (
        f"출발 명제 {_label(edge.source.kind)}: {edge.source.content}\n"
        f"도착 명제 {_label(edge.target.kind)}: {edge.target.content}\n"
        f"간선: 출발 명제 --{edge.relation}--> 도착 명제"
    )
    return Subject(unit_id, context, output)


def _labels(kinds: frozenset[ProposalKind]) -> str:
    return "·".join(label for kind, label in PROPOSAL_KIND_LABELS.items() if kind in kinds)


def _label(kind: str) -> str:
    return f"[{PROPOSAL_KIND_LABELS[ProposalKind(kind)]}]"


class GradeStore:
    """간선 등급을 줄마다 덧붙이는 JSONL 파일입니다. 같은 간선의 뒤 줄이 앞 줄을 덮습니다."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def records(self) -> dict[str, dict[str, Any]]:
        """판정에 성공한 간선 → 등급·태그·이유입니다."""
        if not self._path.exists():
            return {}
        found: dict[str, dict[str, Any]] = {}
        for line in self._path.read_text("utf-8").splitlines():
            record = json.loads(line)
            if "grade" in record:
                found[record["key"]] = record
            else:
                found.pop(record["key"], None)
        return found

    def grades(self) -> dict[str, int]:
        return {key: record["grade"] for key, record in self.records().items()}

    def record_judgment(self, key: str, judgment: Judgment) -> None:
        self._append(
            {
                "key": key,
                "grade": judgment.grade,
                "fix_tag": judgment.fix_tag.value,
                "reason": judgment.reason,
            }
        )

    def record_failure(self, key: str, error: str) -> None:
        self._append({"key": key, "error": error})

    def _append(self, record: Mapping[str, Any]) -> None:
        with self._path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(record, ensure_ascii=False) + "\n")


async def grade_all(
    grader: Grader, subjects: Mapping[str, Subject], store: GradeStore, *, concurrency: int
) -> dict[str, str]:
    """아직 등급이 없는 단위를 동시에 `concurrency` 개까지 판정합니다.

    Returns:
        실패한 단위 → 실패 사유입니다. 한 단위의 실패는 그 단위에서 멈춥니다.
    """
    done = set(store.records())
    gate = asyncio.Semaphore(concurrency)
    failed: dict[str, str] = {}

    async def one(key: str, subject: Subject) -> None:
        async with gate:
            try:
                judgment = await grader.grade(subject)
            except Exception as error:  # 판정자 한 번의 실패는 그 간선의 결측으로만 셉니다
                failed[key] = f"{type(error).__name__}: {error}"
                store.record_failure(key, failed[key])
                return
            store.record_judgment(key, judgment)

    await asyncio.gather(*(one(k, s) for k, s in subjects.items() if k not in done))
    return failed
