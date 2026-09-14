import re

import pytest

from benchmarks.grading.claims.templates import ClaimTask, load_prompt
from tests.paths import DOCS

DRAFT = DOCS / "issues/APP-595-merge-pro-34-and-evaluation/docs/judge-prompts-draft.md"

_SECTION = {
    ClaimTask.DECOMPOSITION: "## 1. 주장 분해",
    ClaimTask.LABEL: "## 2. 주장 라벨",
    ClaimTask.COVERAGE: "## 3. 기준 주장 포함",
    ClaimTask.RELATION: "## 4. 관계 타당성",
    ClaimTask.PAIR: "## 5. 요약 짝비교",
}


def _draft_block(heading: str) -> str:
    section = DRAFT.read_text(encoding="utf-8").split(heading, 1)[1]
    found = re.search(r"```text\n(.*?)\n```", section, re.DOTALL)
    assert found is not None
    return found.group(1)


@pytest.mark.parametrize("task", list(ClaimTask))
def test_프롬프트_파일이_계약_초안의_블록과_글자까지_같다(task: ClaimTask) -> None:
    assert load_prompt(task) == _draft_block(_SECTION[task]) + "\n"
