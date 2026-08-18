# 화자 상태를 받아 담당자 지침을 가른다 (APP-423) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `speakerState`를 선택 필드로 받아 `action_items` 지시를 상태별로 가른다. 화자를 모르는 전사에서 담당자를 지어내지 않게 한다.

**Architecture:** 값은 요청 → `Transcript` → `AnalysisContext` → 섹션 노드로 흐른다. 상태별 문구는 `sections.yml`이 갖고 `SectionPolicy.instruction_for()`가 고른다. **메시지 순서는 안 바꾼다** — 문구를 마지막 `HumanMessage`(섹션 지시)에 이어 붙여 프롬프트 캐시 접두사를 보존한다.

**Tech Stack:** FastAPI, pydantic v2, LangGraph, pytest

**Spec:** `../docs` repo `projects/PRO-32-화자-분리/spec/APP-423/spec.md`

## Global Constraints

- 브랜치는 `feat/app-423/speaker-state`. 커밋 제목은 `feat: [APP-423] 제목`
- **선택 필드 + 기본값 `NONE`.** 필수로 두면 옛 heymoa-server 요청이 전부 400이 되고, 그 400은 server가 **재시도 없이 분석을 마감**하는 코드다
- 레이어 의존은 안쪽으로만. `presentation` → `application` → `domain`
- 매 커밋 전에 전부 통과: `uv run ruff check .` / `uv run ruff format .` / `uv run mypy` / `uv run lint-imports --cache-dir .cache/import-linter` / `uv run pytest -m "not eval"`
- **`_line()` 렌더를 안 고친다.** 이미 `speaker`가 있으면 `"{speaker}: {text}"`다
- `decisions`·`overview`에는 안 붙인다. 담당자를 안 뽑는다

## File Structure

| 파일 | 책임 |
|---|---|
| `src/heymoa/domain/value_objects/speaker_state.py` (신규) | `SpeakerState` StrEnum. 셋의 뜻이 여기 산다 |
| `src/heymoa/domain/entities/transcript.py` | `Transcript.speaker_state` — 전사의 속성이지 요청의 속성이 아니다 |
| `src/heymoa/presentation/schemas/analysis.py` | 요청 수용 + `to_job` 전달 |
| `src/heymoa/application/policies/sections.py` | `SectionPolicy.speaker_instructions` + `instruction_for()` |
| `src/heymoa/infrastructure/config/sections.yml` | `action_items`의 상태별 문구 |
| `src/heymoa/infrastructure/agent/analysis/runtime.py` | `AnalysisContext.speaker_state` — 실행마다 바뀌는 값의 자리 |
| `src/heymoa/infrastructure/agent/analysis/analyzer.py` | 컨텍스트에 싣기 |
| `src/heymoa/infrastructure/agent/analysis/section.py` | `instruction_for(state)` 호출 |

**`AnalysisState`가 아니라 `AnalysisContext`다.** 노드가 읽기만 하는 값이고 실행마다 달라서, `segment_ids`와 같은 이유로 같은 자리에 간다.

---

### Task 1: `SpeakerState`와 `Transcript`

**Files:**
- Create: `src/heymoa/domain/value_objects/speaker_state.py`
- Modify: `src/heymoa/domain/entities/transcript.py`
- Test: `tests/unit/domain/test_transcript.py`

**Interfaces:**
- Produces: `SpeakerState.NONE | LABELED | NAMED` (StrEnum, 값은 대문자 그대로), `Transcript.speaker_state: SpeakerState`

- [x] **Step 1: 실패하는 테스트**

```python
def test_기본_화자_상태는_NONE이다() -> None:
    transcript = Transcript(segments=(_segment(),))
    assert transcript.speaker_state is SpeakerState.NONE
```

- [x] **Step 2: 돌려서 실패 확인** — `AttributeError` / `ImportError`
- [x] **Step 3: enum과 필드 추가**
- [x] **Step 4: 통과 확인**
- [x] **Step 5: 커밋**

### Task 2: 요청 수용

**Files:**
- Modify: `src/heymoa/presentation/schemas/analysis.py`
- Test: `tests/unit/presentation/test_analysis_schema.py`

**Interfaces:**
- Consumes: `SpeakerState` (Task 1)
- Produces: `CreateAnalysisRequest.speaker_state`, `to_job()`이 `Transcript`로 전달

- [x] **Step 1: 실패하는 테스트 둘**

```python
def test_speakerState가_없으면_NONE이다() -> None:
    """옛 heymoa-server 는 이 필드를 안 보낸다. 400 이 되면 배포 순서가 거꾸로 강제된다."""
    request = CreateAnalysisRequest.model_validate(_payload())
    assert request.to_job(_target()).transcript.speaker_state is SpeakerState.NONE


def test_모르는_speakerState는_거절한다() -> None:
    with pytest.raises(ValidationError):
        CreateAnalysisRequest.model_validate(_payload(speakerState="WRONG"))
```

- [x] **Step 2~5**: 실패 확인 → 필드 추가 → 통과 → 커밋

### Task 3: 상태별 문구를 정책에 둔다

**Files:**
- Modify: `src/heymoa/application/policies/sections.py`
- Modify: `src/heymoa/infrastructure/config/sections.yml`
- Test: `tests/unit/application/test_section_policy.py`

**Interfaces:**
- Produces: `SectionPolicy.instruction_for(state: SpeakerState) -> str`

문구를 코드 상수로 두지 않는다. `sections.yml`이 「환경과 무관한 구조」의 자리이고, 지시문이 이미 전부 거기 있다.

- [x] **Step 1: 실패하는 테스트**

```python
def test_화자_문구가_없으면_지시가_그대로다() -> None:
    section = _section(instruction="위 회의에서 정해진 것을 뽑아라.")
    assert section.instruction_for(SpeakerState.NAMED) == "위 회의에서 정해진 것을 뽑아라."


def test_화자_문구가_있으면_지시_뒤에_이어_붙는다() -> None:
    section = _section(
        instruction="위 회의에서 나온 실행 항목을 뽑아라.",
        speaker_instructions={SpeakerState.NAMED: "담당자에 화자 이름을 적는다."},
    )
    assert section.instruction_for(SpeakerState.NAMED).endswith("담당자에 화자 이름을 적는다.")
    # 안 적힌 상태는 그대로다. 셋을 다 안 적어도 된다
    assert section.instruction_for(SpeakerState.NONE) == "위 회의에서 나온 실행 항목을 뽑아라."
```

- [x] **Step 2: 실패 확인** — `AttributeError: 'SectionPolicy' object has no attribute 'instruction_for'`

- [x] **Step 3: 구현**

```python
    speaker_instructions: Mapping[SpeakerState, str] = Field(default_factory=dict)
    """화자 상태별로 덧붙일 한 줄입니다. 안 적은 섹션은 상태와 무관하게 지시가 하나입니다."""

    def instruction_for(self, speaker_state: SpeakerState) -> str:
        """그 상태에서 실제로 보낼 지시입니다.

        **덧붙이지 갈아 끼우지 않습니다.** 두 벌이 되면 갈라집니다.
        """
        extra = self.speaker_instructions.get(speaker_state)
        return f"{self.instruction.rstrip()}\n{extra}" if extra else self.instruction
```

`sections.yml`의 `action_items`에:

```yaml
    speaker_instructions:
      NONE: 담당자는 본문에 이름이 명시된 경우에만 적는다. 화자를 추측하지 않는다.
      LABELED: 담당자에 화자 라벨을 그대로 적는다. 실명을 지어내지 않는다.
      NAMED: 담당자에 화자 이름을 적는다.
```

- [x] **Step 4: 통과 확인 · Step 5: 커밋**

### Task 4: 실행 맥락에 싣고 노드가 쓴다

**Files:**
- Modify: `src/heymoa/infrastructure/agent/analysis/runtime.py`
- Modify: `src/heymoa/infrastructure/agent/analysis/analyzer.py`
- Modify: `src/heymoa/infrastructure/agent/analysis/section.py`
- Test: `tests/unit/infrastructure/agent/analysis/test_section_node.py`

**Interfaces:**
- Consumes: `SectionPolicy.instruction_for` (Task 3), `Transcript.speaker_state` (Task 1)

- [x] **Step 1: 실패하는 테스트**

```python
async def test_섹션_지시에_화자_문구가_실린다() -> None:
    """마지막 HumanMessage 가 지시다. **전사보다 앞에 두면 안 된다** — 세 섹션이 같은
    전사를 쓰고도 프롬프트 캐시 접두사가 갈려 캐시가 한 번도 안 걸린다."""
    model = _recording_model()
    node = build_section_node(_action_items(), model, _prompts(), _limits())
    await node(_state(), _runtime(speaker_state=SpeakerState.NAMED))
    assert "담당자에 화자 이름을 적는다." in model.calls[-1][-1].content
```

- [x] **Step 2: 실패 확인**

- [x] **Step 3: 구현** — `AnalysisContext`에 필드 하나, `analyzer`가 `transcript.speaker_state`를 넘기고, `section.py`가

```python
                    [HumanMessage(section.instruction_for(runtime.context.speaker_state))],
```

- [x] **Step 4: 통과 확인 · Step 5: 커밋**

### Task 5: 계약 대조와 검사 전부

**Files:**
- Test: `tests/contracts.py`가 보는 계약 (필요하면)

- [x] **Step 1**: `uv run ruff check . && uv run ruff format --check .`
- [x] **Step 2**: `uv run mypy`
- [x] **Step 3**: `uv run lint-imports --cache-dir .cache/import-linter`
- [x] **Step 4**: `uv run pytest -m "not eval"`
- [x] **Step 5**: 커밋 · PR

## Self-Review

**Spec coverage** — spec의 「하는 것」 다섯이 Task 1~4에 다 있다. 「안 하는 것」 다섯은 건드리지 않는다.

**미결** — spec의 A6(세 섹션이 프롬프트 캐시를 공유하는가)는 **가짜 모델로 못 잰다.** 캐시 적중은 provider가 세는 값이라 실물 호출이 필요하다. Task 4의 테스트가 **지시가 마지막 메시지에 있다**는 것까지만 지키고, 실제 적중은 배포 뒤 Langfuse의 cached 토큰으로 본다.
