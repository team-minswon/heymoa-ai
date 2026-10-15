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
        .replace("{groups_plain}", _groups_text(notes=False))
        .replace("{groups_tests}", _groups_text(examples=False))
        .replace("{reason_criterion}", (_DIR / "reason_criterion.md").read_text("utf-8").strip())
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


_MODULES = Path(__file__).parents[1] / "prompts" / "v2" / "relations"
DEFAULT_MODULES = ("basis", "oppose", "response", "detail")
"""실시간 관계 묶음의 기본 모듈입니다(10-15 사용자 결정: 4묶음, 실험에서 먼저)."""

GROUPS: dict[str, tuple[str, ...]] = {}
"""관계 묶음 이름 → 세부 관계. `use_modules` 가 채웁니다. 묶음 안에서는 출발·도착 종류로 세부 관계가 하나로 정해집니다."""
_NOTES: dict[str, str] = {}
_BASE = dict(RELATIONS)


def group_of(relation: str) -> str:
    return next(g for g, members in GROUPS.items() if relation in members)


def _groups_text(notes: bool = True, examples: bool = True) -> str:
    """켜 둔 관계 모듈마다 `<relation>` 구획 하나입니다. 묶음 안 세부 종류는 출발·도착 종류로 갈리므로 따로 고르게 하지 않습니다."""
    blocks = []
    for group, members in GROUPS.items():
        rules = [RELATIONS[m] for m in members]
        lines = [
            f'<relation name="{group}">',
            "질문: " + " 또는 ".join(r["question"] for r in rules),
        ]
        if notes and _NOTES.get(group):
            note = _NOTES[group]
            if not examples:  # 판정 지시문은 시험만 보고 지어낸 예는 보지 않습니다
                note = "\n".join(x for x in note.splitlines() if not x.startswith("예("))
            lines.append(note)
        for r in rules:
            same = " 출발과 도착은 같은 종류여야 합니다." if r.get("same_kind_only") else ""
            lines += [
                f"- 출발 {'·'.join(r['sources'])} → 도착 {'·'.join(r['targets'])}, 출발마다 최대 {r['max_targets']}개.{same}",
                f"  성립: {r['holds']}",
                f"  불성립: {r['not_holds']} {r.get('counter_example', '')}".rstrip(),
            ]
        blocks.append("\n".join([*lines, "</relation>"]))
    return "\n\n".join(blocks)


def member_of(members: tuple[str, ...] | list[str], source: Any, target: Any) -> str | None:
    """출발·도착 종류가 맞는 세부 관계입니다. 한 묶음 안에서는 많아야 하나입니다."""
    for name in members:
        rule = RELATIONS[name]
        if rule.get("same_kind_only") and source.kind != target.kind:
            continue
        if source.kind in rule["sources"] and target.kind in rule["targets"]:
            return name
    return None


def use_modules(names: tuple[str, ...] | list[str]) -> None:
    """관계 모듈(`prompts/v2/relations/<이름>.md`)만 켭니다. 후보 탐색·지시문·판정·재현 후보가 같은 범위를 보도록
    정의 표(`RELATIONS`·`GROUPS`)를 그 자리에서 바꿉니다."""
    chosen: dict[str, dict[str, Any]] = {}
    GROUPS.clear()
    _NOTES.clear()
    for name in names:
        text = (_MODULES / f"{name}.md").read_text("utf-8")
        _, head, body = text.split("---", 2)
        meta = yaml.safe_load(head)
        for member in meta["members"]:
            rule = dict(_BASE[member])
            for key in ("targets", "sources", "question"):
                if key in meta:
                    rule[key] = meta[key]
            chosen[member] = rule
        GROUPS[meta["name"]] = tuple(meta["members"])
        _NOTES[meta["name"]] = body.strip()
    RELATIONS.clear()
    RELATIONS.update(
        {k: chosen[k] for k in _BASE if k in chosen}
    )  # 정의 문장 순서를 운영 정책과 같게 둡니다
    prompt.cache_clear()


use_modules(DEFAULT_MODULES)
