"""재설계 v2 지시문을 읽어 공통 정의와 관계 정의를 채워 넣습니다. 다섯 지시문이 같은 정의 문장을 쓰게 하는 자리입니다."""

from functools import cache
from pathlib import Path

import yaml

__all__ = ["RELATIONS", "prompt"]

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
    return text.replace(
        "{definitions}", (_DIR / "definitions.md").read_text("utf-8").strip()
    ).replace("{relations}", _relations_text())


def _relations_text() -> str:
    lines = []
    for name, r in RELATIONS.items():
        lines.append(
            f"- {name}({r['label']}): {', '.join(r['sources'])} → {', '.join(r['targets'])}. "
            f"{r['definition']}{' 출발과 도착은 같은 종류여야 합니다.' if r.get('same_kind_only') else ''} "
            f"성립: {r['holds']} 반례: {r['not_holds']}"
        )
    return "\n".join(lines)
