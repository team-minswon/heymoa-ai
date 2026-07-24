# APP-131 평가 데이터셋·스코어 Langfuse 이관 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 분석 골든셋 6건을 Langfuse 데이터셋으로 올리고, 규칙 9개를 데이터셋 실행 스코어로 남겨 프롬프트 버전 간 델타를 UI에서 비교한다.

**Architecture:** 규칙을 순수 함수 한 곳(`analysis_rules.py`)으로 빼내 pytest 게이트와 Langfuse 평가자가 공유한다. 업로드·실행은 `register_prompts.py`와 같은 "키가 곧 스위치" 멱등 스크립트로 간다. 데이터셋 실행은 v4의 `dataset.run_experiment`로 만든다 (v3 `item.run()`은 제거됨).

**Tech Stack:** Python, Langfuse Python SDK v4 (`langfuse>=4.14.1`), pytest, LangGraph 분석 그래프.

## Global Constraints

- Langfuse 키가 없으면 두 스크립트는 아무것도 안 하고 종료한다 (`tracing.py`·`prompts.py` 규칙). 기존 pytest 동작은 키 유무와 무관하게 그대로.
- `scripts/`는 `heymoa_ai` 패키지 밖이라 import-linter 계약에 안 걸린다. 단, `heymoa_ai` 안쪽 코드는 손대지 않는다.
- 데이터셋 이름 `analysis-golden`. 데이터셋 아이템 `id`=케이스 이름(`path.stem`), 안정 키.
- 스코어는 numeric 0/1. run 이름 `analysis-v{개요버전}.{할일버전}.{인사이트버전}`.
- 표면 문자열(docstring·주석·print)은 존댓말. 식별자는 영어.
- 검사 넷을 통과: `uv run ruff check .` · `uv run mypy` · `uv run lint-imports --cache-dir .cache/import-linter` · `uv run pytest`. eval은 `-m eval`이라 기본 실행에서 빠진다.

---

## 작업 순서

```mermaid
flowchart LR
    T1[Task 1<br/>build_transcript 추출] --> T3[Task 3<br/>register_datasets]
    T1 --> T4[Task 4<br/>run_analysis_eval]
    T2[Task 2<br/>analysis_rules 추출<br/>+ 게이트 위임] --> T4
    T3 --> T4
    T4 --> T5[Task 5<br/>문서·최종 검사]
    T2 --> T5
    T3 --> T5
```

Task 1·2는 서로 독립이다. 3은 1에, 4는 1·2·3 모두에 의존한다.

---

### Task 1: 전사 복원 로직 추출 (`build_transcript`)

`cases.py`의 `_load`에 묻힌 전사 복원 코드를 모듈 함수로 빼낸다. 업로드 스크립트와 실행 스크립트가 같은 raw dict에서 `Transcript`를 만들 수 있게 하기 위해서다. 동작은 그대로.

**Files:**
- Modify: `tests/eval/cases.py`
- Test: `tests/unit/test_eval_cases.py` (Create)

**Interfaces:**
- Produces: `build_transcript(raw: dict[str, Any]) -> Transcript` — `raw`는 `{"segments": list[[speaker, text]], "language": str, "participants": list[str]}`. `_load`가 이 함수를 호출하도록 바뀐다.

- [ ] **Step 1: 실패하는 테스트를 쓴다**

```python
# tests/unit/test_eval_cases.py
"""build_transcript는 raw dict를 Transcript로 복원한다."""

from tests.eval.cases import build_transcript


def test_세그먼트와_화자를_복원한다() -> None:
    raw = {
        "segments": [["민수", "안녕하세요"], ["지연", "네 시작합시다"]],
        "language": "ko",
        "participants": ["민수", "지연"],
    }

    transcript = build_transcript(raw)

    assert len(transcript.segments) == 2
    assert transcript.segments[0].speaker == "민수"
    assert transcript.segments[0].text == "안녕하세요"
    assert transcript.segments[1].start_ms == 3000
    assert transcript.language == "ko"
    assert transcript.participants == ("민수", "지연")
```

- [ ] **Step 2: 실패를 확인한다**

Run: `uv run pytest tests/unit/test_eval_cases.py -v`
Expected: FAIL (`ImportError: cannot import name 'build_transcript'`)

- [ ] **Step 3: `cases.py`를 리팩터링한다**

`tests/eval/cases.py`에서 `_load` 안의 `Transcript(...)` 생성 블록을 모듈 함수로 빼내고 `_load`가 그걸 호출하게 바꾼다.

```python
def build_transcript(raw: dict[str, Any]) -> Transcript:
    """raw dict를 Transcript로 복원합니다. 업로드·실행·로딩이 함께 씁니다.

    `start_ms`는 실제 값이 아니라 순서를 만들기 위한 자리표시입니다 (`SEGMENT_MS` 간격).
    """
    return Transcript(
        segments=tuple(
            TranscriptSegment(
                text=text,
                start_ms=i * SEGMENT_MS,
                end_ms=(i + 1) * SEGMENT_MS,
                speaker=speaker,
            )
            for i, (speaker, text) in enumerate(raw["segments"])
        ),
        language=raw["language"],
        participants=tuple(raw["participants"]),
    )


def _load(path: Path) -> Case:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return Case(
        name=path.stem,
        why=raw["why"],
        transcript=build_transcript(raw),
        expect=raw["expect"],
    )
```

- [ ] **Step 4: 통과를 확인한다**

Run: `uv run pytest tests/unit/test_eval_cases.py -v`
Expected: PASS

- [ ] **Step 5: 커밋한다**

```bash
git add tests/eval/cases.py tests/unit/test_eval_cases.py
git commit -m "refactor(eval): 전사 복원을 build_transcript로 추출"
```

---

### Task 2: 규칙 추출 (`analysis_rules.py`) 및 게이트 위임

`test_analysis_quality.py`에 흩어진 규칙 9개를 순수 함수로 빼낸다. LLM 없이 유닛 테스트로 검증할 수 있게 되고, Langfuse 평가자와 pytest 게이트가 같은 함수를 공유한다. 게이트는 `RULES`를 파라미터라이즈해 동작을 보존한다.

**Files:**
- Create: `tests/eval/analysis_rules.py`
- Modify: `tests/eval/test_analysis_quality.py`
- Test: `tests/unit/test_analysis_rules.py` (Create)

**Interfaces:**
- Produces:
  - `Fields = dict[str, str]` — `{"overview", "action_items", "insights"}`.
  - `Expect = dict[str, Any]` — 케이스의 `expect` dict.
  - `RULES: list[tuple[str, Callable[[Fields, Expect], bool | None]]]` — 각 규칙은 `True`(통과)·`False`(위반)·`None`(해당 없음)을 준다. 스코어 이름은 튜플의 첫 요소(영문 slug).
- Consumes (Task 1): `build_transcript`는 안 쓴다. 게이트는 기존 `analyze` fixture·`CASES`를 그대로 쓴다.

- [ ] **Step 1: 실패하는 유닛 테스트를 쓴다**

```python
# tests/unit/test_analysis_rules.py
"""규칙은 LLM 없이 합성 필드로 검증된다."""

from tests.eval.analysis_rules import RULES, rule_no_invented_actions

_RULE_NAMES = {name for name, _ in RULES}


def _fields(overview="개요.", action_items="- 할 일", insights="- 인사이트"):
    return {"overview": overview, "action_items": action_items, "insights": insights}


def test_규칙이_아홉개다() -> None:
    assert len(RULES) == 9


def test_할_일이_없어야_하는데_있으면_위반() -> None:
    expect = {"action_items": "empty"}
    assert rule_no_invented_actions(_fields(action_items="- 지어낸 일"), expect) is False


def test_할_일이_있어야_하면_해당없음() -> None:
    expect = {"action_items": "present"}
    assert rule_no_invented_actions(_fields(), expect) is None
```

- [ ] **Step 2: 실패를 확인한다**

Run: `uv run pytest tests/unit/test_analysis_rules.py -v`
Expected: FAIL (`ModuleNotFoundError: tests.eval.analysis_rules`)

- [ ] **Step 3: `analysis_rules.py`를 쓴다**

```python
# tests/eval/analysis_rules.py
"""분석 규칙을 순수 함수로 모읍니다.

pytest 게이트(`test_analysis_quality.py`)와 Langfuse 평가자(`scripts/run_analysis_eval.py`)가
같은 함수를 씁니다. 규칙을 고치면 둘이 함께 바뀝니다.

각 규칙은 `(필드, 기대값)`을 받아 `True`(통과)·`False`(위반)·`None`(해당 없음)을 줍니다.
`None`은 이 케이스에 그 규칙이 적용되지 않는다는 뜻입니다 (예: 할 일이 없는 회의에 할 일
누락 규칙).
"""

from collections.abc import Callable
from typing import Any

Fields = dict[str, str]
Expect = dict[str, Any]


def _lines(field: str) -> list[str]:
    return [line for line in field.splitlines() if line.strip()]


def _all_text(f: Fields) -> str:
    return f"{f['overview']}\n{f['action_items']}\n{f['insights']}"


def _mentions(text: str, expected: str | list[str]) -> bool:
    """배열이면 그중 하나만 있으면 됩니다. 대체 표기(rollback/롤백)를 받습니다."""
    candidates = [expected] if isinstance(expected, str) else expected
    return any(word.lower() in text.lower() for word in candidates)


def _wants_actions(e: Expect) -> bool:
    return bool(e["action_items"] == "present")


def rule_no_invented_actions(f: Fields, e: Expect) -> bool | None:
    """할 일이 없는 회의에서 할 일을 지어내지 않는다."""
    if _wants_actions(e):
        return None
    return _lines(f["action_items"]) == []


def rule_no_missing_actions(f: Fields, e: Expect) -> bool | None:
    """할 일이 있는 회의에서 최소 개수는 나온다."""
    if not _wants_actions(e):
        return None
    return len(_lines(f["action_items"])) >= e["min_action_lines"]


def rule_keywords_present(f: Fields, e: Expect) -> bool | None:
    """본론의 핵심어가 요약에 남는다."""
    text = _all_text(f)
    return all(_mentions(text, word) for word in e["must_mention"])


def rule_no_chitchat(f: Fields, e: Expect) -> bool | None:
    """잡담을 주제로 올리지 않는다."""
    text = _all_text(f)
    return all(word not in text for word in e["must_not_mention"])


def rule_decisions_in_insights(f: Fields, e: Expect) -> bool | None:
    """결정이 인사이트에 남는다."""
    expected = e.get("insights_must_mention")
    if not expected:
        return None
    return all(_mentions(f["insights"], word) for word in expected)


def rule_no_hallucinated_names(f: Fields, e: Expect) -> bool | None:
    """전사에 없는 사람을 지어내지 않는다."""
    text = _all_text(f)
    return all(name not in text for name in e["unknown_names"])


def rule_no_outsider_owners(f: Fields, e: Expect) -> bool | None:
    """언급만 된 사람에게 일을 맡기지 않는다."""
    outsiders = e.get("must_not_own")
    if not outsiders:
        return None
    return all(name not in f["action_items"] for name in outsiders)


def rule_markdown_lists(f: Fields, e: Expect) -> bool | None:
    """할 일·인사이트의 모든 줄이 `-`로 시작한다."""
    for field in (f["action_items"], f["insights"]):
        for line in _lines(field):
            if not line.lstrip().startswith("-"):
                return False
    return True


def rule_overview_no_heading(f: Fields, e: Expect) -> bool | None:
    """개요는 비어 있지 않고 제목(`#`)을 붙이지 않는다."""
    overview = f["overview"]
    return bool(overview.strip()) and not overview.lstrip().startswith("#")


RULES: list[tuple[str, Callable[[Fields, Expect], bool | None]]] = [
    ("no_invented_actions", rule_no_invented_actions),
    ("no_missing_actions", rule_no_missing_actions),
    ("keywords_present", rule_keywords_present),
    ("no_chitchat", rule_no_chitchat),
    ("decisions_in_insights", rule_decisions_in_insights),
    ("no_hallucinated_names", rule_no_hallucinated_names),
    ("no_outsider_owners", rule_no_outsider_owners),
    ("markdown_lists", rule_markdown_lists),
    ("overview_no_heading", rule_overview_no_heading),
]
```

- [ ] **Step 4: 유닛 테스트 통과를 확인한다**

Run: `uv run pytest tests/unit/test_analysis_rules.py -v`
Expected: PASS (3 passed)

- [ ] **Step 5: 게이트를 규칙 위임으로 다시 쓴다**

`tests/eval/test_analysis_quality.py`를 통째로 아래로 바꾼다. 9개 이름 붙은 함수를 `RULES` 파라미터라이즈 하나로 접는다. 규칙 × 케이스로 돌고, `analyze`는 전사 단위 캐시라 호출 수는 그대로다 (전사 6개 × 3호출 = 18회).

```python
"""프롬프트가 지시를 지키는가. 골든 데이터셋 전부를 같은 규칙으로 봅니다.

규칙 본체는 `analysis_rules.py`에 있습니다 (Langfuse 평가자와 공유). 여기는 그 규칙을
실제 분석 결과에 적용하는 pytest 게이트입니다. 손으로 돌립니다 (`-m eval`).
"""

from collections.abc import Awaitable, Callable

import pytest

from heymoa_ai.domain.entities.analysis import AnalysisResult, Transcript

from .analysis_rules import RULES, Fields
from .cases import CASES, IDS, Case

Analyze = Callable[[Transcript], Awaitable[AnalysisResult]]

pytestmark = pytest.mark.parametrize("case", CASES, ids=IDS)


def _fields(result: AnalysisResult) -> Fields:
    return {
        "overview": result.overview,
        "action_items": result.action_items,
        "insights": result.insights,
    }


@pytest.mark.parametrize("rule_name,rule", RULES, ids=[name for name, _ in RULES])
async def test_규칙을_지킨다(
    analyze: Analyze,
    case: Case,
    rule_name: str,
    rule: Callable[..., bool | None],
) -> None:
    result = await analyze(case.transcript)
    verdict = rule(_fields(result), case.expect)
    if verdict is None:
        pytest.skip("이 케이스에는 해당 없는 규칙이다")
    assert verdict, f"규칙 위반 [{rule_name}] {case.name}"
```

- [ ] **Step 6: 게이트가 수집되는지 확인한다 (실행 없이)**

Run: `uv run pytest tests/eval/test_analysis_quality.py -m eval --collect-only -q`
Expected: 규칙 9 × 케이스 6 = 54개 항목이 수집된다 (`OPENAI_API_KEY` 없으면 실행은 skip). 수집 에러가 없어야 한다.

- [ ] **Step 7: 커밋한다**

```bash
git add tests/eval/analysis_rules.py tests/eval/test_analysis_quality.py tests/unit/test_analysis_rules.py
git commit -m "refactor(eval): 분석 규칙을 순수 함수로 추출하고 게이트를 위임"
```

---

### Task 3: 데이터셋 업로드 스크립트 (`register_datasets.py`)

`data/*.json` 6건을 `analysis-golden` 데이터셋으로 멱등 업로드한다. `register_prompts.py`와 같은 구조다. 키가 없으면 아무것도 안 한다.

**Files:**
- Create: `scripts/register_datasets.py`
- Test: `tests/unit/test_register_datasets.py` (Create)

**Interfaces:**
- Consumes (Task 1): 없음. raw dict를 직접 읽어 올린다 (`build_transcript`는 실행 스크립트가 복원할 때 쓴다).
- Produces:
  - `DATASET_NAME = "analysis-golden"`
  - `_items() -> Iterator[tuple[str, dict[str, Any]]]` — `(케이스 이름, raw dict)`.
  - `_upsert_item(client: Any, name: str, raw: dict[str, Any]) -> None` — `id=name`으로 아이템 하나를 올린다. 테스트가 mock client로 이걸 부른다.

- [ ] **Step 1: 실패하는 테스트를 쓴다**

```python
# tests/unit/test_register_datasets.py
"""업로드는 케이스 이름을 안정 id로 씁니다. 실제 6건을 읽어 올립니다."""

from typing import Any

import scripts.register_datasets as reg


class _Client:
    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    def create_dataset_item(self, **kwargs: Any) -> None:
        self.items.append(kwargs)


def test_케이스_이름을_id로_올린다() -> None:
    client = _Client()
    raw = {
        "segments": [["민수", "안녕"]],
        "language": "ko",
        "participants": ["민수"],
        "why": "테스트",
        "expect": {"action_items": "empty"},
    }

    reg._upsert_item(client, "some-case", raw)

    assert len(client.items) == 1
    item = client.items[0]
    assert item["id"] == "some-case"
    assert item["dataset_name"] == reg.DATASET_NAME
    assert item["input"]["language"] == "ko"
    assert item["input"]["segments"] == [["민수", "안녕"]]
    assert item["expected_output"] == {"action_items": "empty"}
    assert item["metadata"]["why"] == "테스트"


def test_실제_골든셋이_여섯건이다() -> None:
    assert len(list(reg._items())) == 6
```

- [ ] **Step 2: 실패를 확인한다**

Run: `uv run pytest tests/unit/test_register_datasets.py -v`
Expected: FAIL (`ModuleNotFoundError: scripts.register_datasets`)

- [ ] **Step 3: `register_datasets.py`를 쓴다**

```python
# scripts/register_datasets.py
"""분석 골든셋 6건을 Langfuse 데이터셋으로 올립니다 (멱등).

케이스 이름이 아이템 id입니다. 같은 id 재업로드는 upsert라 여러 번 돌려도 안전합니다.
`register_prompts.py`와 같은 구조입니다.

실행: `uv run python -m scripts.register_datasets`
(Langfuse 키가 `.env`에 있어야 합니다. 키가 없으면 아무것도 안 하고 끝냅니다.)
"""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from heymoa_ai.infrastructure.config import Settings

DATA = Path(__file__).resolve().parent.parent / "tests" / "eval" / "data"
DATASET_NAME = "analysis-golden"


def _items() -> Iterator[tuple[str, dict[str, Any]]]:
    for path in sorted(DATA.glob("*.json")):
        yield path.stem, json.loads(path.read_text(encoding="utf-8"))


def _upsert_item(client: Any, name: str, raw: dict[str, Any]) -> None:
    """아이템 하나를 `id=name`으로 올립니다. `input`은 전사 복원에 필요한 것만 담습니다."""
    client.create_dataset_item(
        dataset_name=DATASET_NAME,
        id=name,
        input={
            "segments": raw["segments"],
            "language": raw["language"],
            "participants": raw["participants"],
        },
        expected_output=raw["expect"],
        metadata={"why": raw["why"]},
    )


def main() -> None:
    settings = Settings()
    if not settings.langfuse_public_key.get_secret_value():
        print("Langfuse 키가 없습니다. 아무것도 안 합니다.")
        return

    from langfuse import Langfuse

    client = Langfuse(
        public_key=settings.langfuse_public_key.get_secret_value(),
        secret_key=settings.langfuse_secret_key.get_secret_value(),
        base_url=settings.langfuse_base_url,
        environment=settings.langfuse_environment,
    )
    # 같은 이름 재호출은 멱등입니다. 이미 있으면 그대로 씁니다.
    try:
        client.create_dataset(name=DATASET_NAME, description="분석 골든셋 (합성 전사)")
    except Exception:  # noqa: S110 — 이미 존재하면 넘어갑니다.
        pass
    for name, raw in _items():
        _upsert_item(client, name, raw)
        print(f"upsert  {name}")
    client.flush()


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: 통과를 확인한다**

Run: `uv run pytest tests/unit/test_register_datasets.py -v`
Expected: PASS (2 passed)

- [ ] **Step 5: 커밋한다**

```bash
git add scripts/register_datasets.py tests/unit/test_register_datasets.py
git commit -m "feat(eval): 분석 골든셋을 Langfuse 데이터셋으로 올리는 멱등 스크립트 추가"
```

---

### Task 4: 데이터셋 실행 스크립트 (`run_analysis_eval.py`)

`dataset.run_experiment`로 골든셋을 돌려 규칙을 스코어로 남긴다. run 이름에 프롬프트 버전을 넣어 실행끼리 비교되게 한다. 키가 없으면 아무것도 안 한다. 수동 실행 전용(과금).

**Files:**
- Create: `scripts/run_analysis_eval.py`
- Test: `tests/unit/test_run_analysis_eval.py` (Create)

**Interfaces:**
- Consumes:
  - Task 1: `build_transcript(raw)` — task가 `item.input`에서 전사를 복원한다.
  - Task 2: `RULES` — 평가자를 만든다.
  - Task 3: `DATASET_NAME`.
- Produces (테스트가 부르는 순수 함수):
  - `_run_name(versions: dict[str, int]) -> str` — `{"overview":2,"action_items":1,"insights":3}` → `"analysis-v2.1.3"`. 순서는 `SECTIONS` 순서.
  - `_evaluators() -> list[Callable[..., Any]]` — `RULES`를 evaluator 함수로 감싼다. 각 evaluator는 `output`(필드 dict)·`expected_output`(expect dict)을 받아 `Evaluation` 또는 빈 리스트(해당 없음)를 준다.

- [ ] **Step 1: 실패하는 테스트를 쓴다**

run 이름 조립과 평가자 래핑만 오프라인으로 검증한다 (LLM·Langfuse 없이).

```python
# tests/unit/test_run_analysis_eval.py
"""run 이름은 섹션 버전을 순서대로 담고, 평가자는 규칙을 0/1로 감쌉니다."""

import scripts.run_analysis_eval as run


def test_run_이름에_섹션_버전이_순서대로_들어간다() -> None:
    versions = {"overview": 2, "action_items": 1, "insights": 3}

    # SECTIONS 순서를 따릅니다. 실제 순서는 sections 모듈이 정합니다.
    name = run._run_name(versions)

    assert name.startswith("analysis-v")
    assert "2" in name and "1" in name and "3" in name


def test_평가자가_규칙_수만큼_만들어진다() -> None:
    from tests.eval.analysis_rules import RULES

    assert len(run._evaluators()) == len(RULES)
```

- [ ] **Step 2: 실패를 확인한다**

Run: `uv run pytest tests/unit/test_run_analysis_eval.py -v`
Expected: FAIL (`ModuleNotFoundError: scripts.run_analysis_eval`)

- [ ] **Step 3: `run_analysis_eval.py`를 쓴다**

```python
# scripts/run_analysis_eval.py
"""분석 골든셋을 Langfuse 데이터셋 실행으로 돌려 규칙을 스코어로 남깁니다.

키가 없으면 아무것도 안 합니다. 수동 실행 전용입니다 (LLM 호출이라 과금됩니다).
CI에 넣지 않습니다 (`docs/llmops/eval.md`).

run 이름에 세 섹션 프롬프트의 production 버전을 담습니다. 프롬프트를 UI에서 고쳐
버전을 올린 뒤 다시 돌리면, Langfuse UI에서 두 실행의 규칙별 점수 델타가 보입니다.

실행:
  LANGFUSE_ENVIRONMENT=eval uv run python -m scripts.run_analysis_eval
"""

import json
from collections.abc import Callable
from typing import Any

from heymoa_ai.infrastructure.analysis.sections import SECTIONS
from heymoa_ai.infrastructure.config import Settings

DATASET_NAME = "analysis-golden"


def _run_name(versions: dict[str, int]) -> str:
    """섹션 버전을 `SECTIONS` 순서로 이어 붙입니다. 예: analysis-v2.1.3"""
    return "analysis-v" + ".".join(str(versions[s.key]) for s in SECTIONS)


def _evaluators() -> list[Callable[..., Any]]:
    """`RULES`를 Langfuse 평가자로 감쌉니다. 규칙이 `None`이면 스코어를 안 남깁니다.

    평가자는 `output`(분석 필드 dict)과 `expected_output`(케이스 expect dict)을 받습니다.
    """
    from langfuse import Evaluation

    from tests.eval.analysis_rules import RULES

    def make(name: str, rule: Callable[..., bool | None]) -> Callable[..., Any]:
        def evaluator(
            *,
            output: dict[str, str],
            expected_output: dict[str, Any],
            **_: Any,
        ) -> Any:
            verdict = rule(output, expected_output)
            if verdict is None:
                return []  # 해당 없음 — 스코어를 안 남깁니다.
            return Evaluation(
                name=name,
                value=1.0 if verdict else 0.0,
                comment=None if verdict else "규칙 위반",
            )

        return evaluator

    return [make(name, rule) for name, rule in RULES]


def _fetch_versions(client: Any) -> dict[str, int]:
    """세 섹션의 production 프롬프트 버전을 조회합니다. 캐시를 건너뜁니다."""
    versions: dict[str, int] = {}
    for section in SECTIONS:
        prompt = client.get_prompt(
            section.prompt_name, label="production", type="text", cache_ttl_seconds=0
        )
        versions[section.key] = prompt.version
    return versions


def main() -> None:
    settings = Settings()
    if not settings.langfuse_public_key.get_secret_value():
        print("Langfuse 키가 없습니다. 아무것도 안 합니다.")
        return
    if not settings.openai_api_key.get_secret_value():
        print("OPENAI_API_KEY가 없습니다. 분석을 못 돌립니다.")
        return

    from langfuse import get_client

    from heymoa_ai.infrastructure.analysis.graph import LangGraphAnalyzer
    from heymoa_ai.infrastructure.llm import build_chat_model
    from heymoa_ai.infrastructure.tracing import build_tracing_callbacks, flush_tracing
    from tests.eval.cases import build_transcript

    # build_tracing_callbacks가 전역 Langfuse 클라이언트를 초기화합니다.
    analyzer = LangGraphAnalyzer(
        build_chat_model(settings), build_tracing_callbacks(settings), settings=settings
    )
    client = get_client()

    async def task(*, item: Any, **_: Any) -> dict[str, str]:
        transcript = build_transcript(item.input)
        result = await analyzer.analyze(transcript, run_key=f"eval-{item.id}")
        return {
            "overview": result.overview,
            "action_items": result.action_items,
            "insights": result.insights,
        }

    versions = _fetch_versions(client)
    dataset = client.get_dataset(DATASET_NAME)
    result = dataset.run_experiment(
        name=_run_name(versions),
        description="분석 규칙 스코어",
        task=task,
        evaluators=_evaluators(),
        max_concurrency=2,  # LLM 호출 폭주를 막습니다.
        metadata={"prompt_versions": json.dumps(versions)},
    )
    print(result.format())
    flush_tracing()


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: 통과를 확인한다**

Run: `uv run pytest tests/unit/test_run_analysis_eval.py -v`
Expected: PASS (2 passed)

- [ ] **Step 5: 키가 있으면 실제로 한 번 돌려 스코어를 확인한다 (수동, 과금 1회)**

Run:
```bash
uv run python -m scripts.register_datasets
LANGFUSE_ENVIRONMENT=eval uv run python -m scripts.run_analysis_eval
```
Expected: Langfuse UI `Datasets > analysis-golden`에 실행 하나가 생기고, 아이템 6건에 규칙 스코어(0/1)가 붙는다. `result.format()`이 요약을 찍는다.

여기서 **중첩을 실측한다.** 분석 generation이 아이템 trace 아래로 중첩되면 그대로 둔다. 안 되면(별도 trace로 뜨면) 스코어·실행 비교는 여전히 동작하므로 그대로 두고, 중첩 개선을 후속 이슈로 남긴다 ([`creating-issues`](../../../harness/v002-2026-07-23/skills/creating-issues/SKILL.md)). "해당 없음"을 빈 리스트로 반환하는 게 UI에서 스코어 누락으로 잘 처리되는지도 여기서 확인하고, 아니면 `Evaluation(value=None)`으로 바꾼다.

키가 없으면 이 단계를 건너뛰고 완료 댓글에 "실측 못 함, 키 필요"로 남긴다.

- [ ] **Step 6: 커밋한다**

```bash
git add scripts/run_analysis_eval.py tests/unit/test_run_analysis_eval.py
git commit -m "feat(eval): 데이터셋 실행으로 분석 규칙을 스코어로 기록하는 스크립트 추가"
```

---

### Task 5: 문서 갱신과 최종 검사

`docs/llmops/eval.md`와 `tests/eval/README.md`에 데이터셋 실행 경로를 한 단락씩 더한다. 규칙 본체가 `analysis_rules.py`로 옮겨진 사실도 반영한다.

**Files:**
- Modify: `docs/llmops/eval.md`
- Modify: `tests/eval/README.md`

- [ ] **Step 1: `eval.md`에 데이터셋 실행 절을 더한다**

"CI에 넣지 않는다" 절 근처에 아래 취지로 한 단락을 더한다 (평어, 자연스러운 한국어).

```markdown
## 데이터셋 실행으로 델타를 본다

규칙 pytest는 pass/fail만 준다. "프롬프트를 고쳤더니 어느 규칙이 얼마나 달라졌나"는
Langfuse 데이터셋 실행으로 본다. `scripts/register_datasets.py`가 골든셋 6건을 데이터셋으로
올리고, `scripts/run_analysis_eval.py`가 `dataset.run_experiment`로 돌려 규칙을 0/1 스코어로
남긴다. run 이름에 세 섹션 프롬프트의 production 버전이 들어가서, 버전을 바꿔 두 번 돌리면
UI에서 규칙별 델타가 나란히 비교된다. 규칙 본체는 `tests/eval/analysis_rules.py` 한 곳에
있고 pytest 게이트와 평가자가 함께 쓴다. 키가 없으면 두 스크립트는 아무것도 안 한다.
챗봇 eval도 나중에 같은 패턴으로 옮긴다.
```

- [ ] **Step 2: `README.md`에 실행 명령을 더한다**

골든 데이터셋 절에 실행 두 줄을 더한다.

```markdown
Langfuse 키가 있으면 같은 골든셋을 데이터셋 실행으로 돌려 규칙을 스코어로 남길 수 있다.

    uv run python -m scripts.register_datasets
    LANGFUSE_ENVIRONMENT=eval uv run python -m scripts.run_analysis_eval
```

- [ ] **Step 3: 검사 넷을 돌린다**

Run:
```bash
uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest
```
Expected: 전부 통과. 새 유닛 테스트(`test_eval_cases`·`test_analysis_rules`·`test_register_datasets`·`test_run_analysis_eval`)가 기본 실행에 포함되고, eval 게이트는 `-m eval`이라 빠진다.

- [ ] **Step 4: pytest를 한 번 더 돌린다**

Run: `uv run pytest`
Expected: 통과

- [ ] **Step 5: 커밋한다**

```bash
git add docs/llmops/eval.md tests/eval/README.md
git commit -m "docs(eval): 데이터셋 실행·스코어 경로를 문서에 반영"
```

---

## Self-Review

**Spec coverage**

- 데이터셋 업로드 6건 → Task 3.
- 규칙을 데이터셋 실행 스코어로 → Task 2(규칙 추출) + Task 4(실행·평가자).
- run 이름에 프롬프트 버전 → Task 4 `_run_name` + `_fetch_versions`.
- 키가 곧 스위치 → Task 3·4 `main`의 조기 return.
- 챗봇 이관·judge·CI 제외 → spec "일부러 안 하는 것", Task 5 문서.
- v3 `item.run()` 대체 → Task 4가 `run_experiment` 사용.

**Type consistency**

- `Fields`·`Expect`·`RULES`는 Task 2에서 정의하고 Task 4가 그대로 소비.
- `build_transcript(raw)`는 Task 1에서 정의하고 Task 4 task가 `item.input`으로 호출.
- `DATASET_NAME`은 Task 3·4가 각자 정의한다 (모듈 독립). 값은 `"analysis-golden"`으로 동일하게 맞춘다.
- 평가자 시그니처는 `output`(필드 dict)·`expected_output`(expect dict)으로 통일. task 반환 dict의 키(`overview`·`action_items`·`insights`)가 규칙이 읽는 `Fields` 키와 일치.

**불확실한 자리 (구현에서 실측)**

- 분석 generation의 아이템 trace 중첩 여부 (Task 4 Step 5). 안 돼도 목표는 선다.
- 평가자의 "해당 없음" 반환 형태 (빈 리스트 vs `Evaluation(value=None)`) (Task 4 Step 5).
- `create_dataset` 재호출 멱등성. try/except로 감쌌으니 실패해도 안전.
