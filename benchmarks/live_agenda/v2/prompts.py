"""재설계 v2 지시문을 읽어 공통 정의와 관계 정의를 채워 넣습니다. 다섯 지시문이 같은 정의 문장을 쓰게 하는 자리입니다."""

from functools import cache
from pathlib import Path
from typing import Any

import yaml

__all__ = ["GROUPS", "RELATIONS", "group_of", "member_of", "prompt"]

_DIR = Path(__file__).parents[1] / "prompts" / "v2"
_POLICY = Path(__file__).parents[3] / "src/heymoa/infrastructure/policies/relations.yml"
RELATIONS = {
    name: rule
    for name, rule in yaml.safe_load(_POLICY.read_text("utf-8"))["relations"].items()
    if name != "BELONGS_TO"
}
"""관계 간선으로 다루는 종류입니다. 안건 소속(BELONGS_TO)은 안건 연산이 따로 맡습니다."""


@cache
def prompt(name: str) -> str:
    text = (_DIR / f"{name}.md").read_text("utf-8")
    return (
        text.replace("{definitions}", (_DIR / "definitions.md").read_text("utf-8").strip())
        .replace("{relations}", _relations_text())
        .replace("{questions}", _questions_text())
        .replace("{groups}", _groups_text())
    )


def _relations_text() -> str:
    lines = []
    for name, r in RELATIONS.items():
        lines.append(
            f"- {name}({r['label']}): {', '.join(r['sources'])} → {', '.join(r['targets'])}. "
            f"{r['definition']}{' 출발과 도착은 같은 종류여야 합니다.' if r.get('same_kind_only') else ''} "
            f"성립: {r['holds']} 반례: {r['not_holds']}"
        )
    return "\n".join(lines)


def _questions_text() -> str:
    """관계 노드가 쓰는 관계 종류별 질문입니다. 운영 관계 판정과 같은 문장(`relations.yml`)입니다."""
    lines = []
    for name, r in RELATIONS.items():
        same = " 출발과 도착은 같은 종류여야 합니다." if r.get("same_kind_only") else ""
        lines += [
            f"- {name}({r['label']}): {r['question']} 새 요약이 {', '.join(r['sources'])}일 때 "
            f"{', '.join(r['targets'])} 후보에서 최대 {r['max_targets']}개.{same}",
            f"  성립: {r['holds']}",
            f"  불성립: {r['not_holds']} {r.get('counter_example', '')}".rstrip(),
        ]
    return "\n".join(lines)


GROUPS = {
    "근거": ("SUPPORTS", "EXPLAINS"),
    "반대": ("CHALLENGES",),
    "대응": ("ADDRESSES", "IMPLEMENTS", "UPDATES"),
    "구체화": ("DETAILS",),
}
"""실시간 관계 묶음입니다(10-15 사용자 결정, 실험에서 먼저). 묶음 안에서는 출발·도착 종류로 세부 종류가 하나로 정해집니다."""


def group_of(relation: str) -> str:
    return next(g for g, members in GROUPS.items() if relation in members)


def _groups_text() -> str:
    """관계 묶음의 질문·성립·불성립입니다. 묶음 안 세부 종류는 출발·도착 종류로 갈리므로 따로 고르게 하지 않습니다."""
    lines = []
    for group, members in GROUPS.items():
        rules = [RELATIONS[m] for m in members]
        lines.append(f"- {group}: " + " 또는 ".join(r["question"] for r in rules))
        for r in rules:
            same = " 출발과 도착은 같은 종류여야 합니다." if r.get("same_kind_only") else ""
            lines += [
                f"  - 새 요약이 {', '.join(r['sources'])}이고 후보가 {', '.join(r['targets'])}일 때, 최대 {r['max_targets']}개.{same}",
                f"    성립: {r['holds']}",
                f"    불성립: {r['not_holds']} {r.get('counter_example', '')}".rstrip(),
            ]
    return "\n".join(lines)


def member_of(members: tuple[str, ...] | list[str], source: Any, target: Any) -> str | None:
    """출발·도착 종류가 맞는 세부 관계입니다. 한 묶음 안에서는 많아야 하나입니다."""
    for name in members:
        rule = RELATIONS[name]
        if rule.get("same_kind_only") and source.kind != target.kind:
            continue
        if source.kind in rule["sources"] and target.kind in rule["targets"]:
            return name
    return None
