# APP-131 평가 데이터셋·스코어 Langfuse 이관

분석 골든셋 6건을 Langfuse 데이터셋으로 올리고, 규칙 9개의 pass/fail을 데이터셋 실행의
스코어로 남긴다. 목표는 하나다. 프롬프트 버전을 바꿔 두 번 돌리면 Langfuse UI에서 규칙별
점수 델타가 보이는 것.

지금은 `tests/eval/`의 규칙 pytest가 초록/빨강만 준다. "프롬프트를 고쳤더니 어느 규칙이
얼마나 좋아지거나 나빠졌나"를 못 본다. 데이터셋 실행으로 감싸면 실행끼리 비교가 된다.

## 전체 구조

```mermaid
flowchart TD
    subgraph 레포
        데이터[`tests/eval/data/*.json`<br/>합성 전사 6건]
        규칙[`tests/eval/analysis_rules.py`<br/>규칙 9개 순수 함수]
        업로드[`scripts/register_datasets.py`]
        실행[`scripts/run_analysis_eval.py`]
        게이트[`tests/eval/test_analysis_quality.py`<br/>손으로 돌리는 pass/fail]
    end
    subgraph Langfuse
        셋[데이터셋<br/>`analysis-golden`]
        런[데이터셋 실행<br/>이름=프롬프트 버전]
        스코어[규칙별 스코어<br/>0/1]
    end

    데이터 --> 업로드 --> 셋
    데이터 --> 게이트
    규칙 --> 게이트
    셋 --> 실행
    규칙 --> 실행 --> 런 --> 스코어
    실행 -. 분석 호출 .-> 런
```

규칙은 한 곳(`analysis_rules.py`)에만 산다. pytest 게이트와 Langfuse 평가자가 같은 함수를
쓴다. 규칙을 고치면 둘이 함께 바뀐다.

## 핵심 흐름

```mermaid
sequenceDiagram
    participant 운영자
    participant 실행 as `run_analysis_eval`
    participant LF as Langfuse
    participant 분석 as `LangGraphAnalyzer`

    운영자->>LF: 프롬프트를 UI에서 고침 (v1 → v2)
    운영자->>실행: 수동 실행
    실행->>LF: production 프롬프트 3개 버전 조회
    Note over 실행: run 이름 = `analysis-v{개요}.{할일}.{인사이트}`
    실행->>LF: `dataset.run_experiment(task, evaluators)`
    loop 케이스 6건
        LF->>분석: task(item) — 전사 복원 후 analyze
        분석-->>LF: 개요·할일·인사이트 (같은 trace에 중첩)
        LF->>LF: 평가자 9개 → 규칙별 스코어 0/1
    end
    운영자->>LF: 두 실행을 UI에서 나란히 비교 → 규칙별 델타
```

## 무엇을 만드나

| 산출물 | 무엇 | 키가 없으면 |
|---|---|---|
| `scripts/register_datasets.py` | data 6건을 `analysis-golden` 데이터셋으로 멱등 업로드. `id`=케이스 이름 | 안내만 찍고 종료 |
| `tests/eval/analysis_rules.py` | 규칙 9개를 `(필드, 기대값) -> bool \| None` 순수 함수로. `None`은 해당 없음 | 무관 (LLM 안 씀) |
| `scripts/run_analysis_eval.py` | `dataset.run_experiment`로 실행. task=분석, evaluators=규칙, run 이름=프롬프트 버전 | 안내만 찍고 종료 |

기존 파일 변경은 둘뿐이다. `tests/eval/cases.py`에서 전사 복원 로직을 `build_transcript`로
빼내 업로드·실행·로딩이 함께 쓴다. `tests/eval/test_analysis_quality.py`는 규칙을
`analysis_rules.py`로 위임하고 `RULES`를 파라미터라이즈한다. 동작은 그대로다.

## 키가 곧 스위치

`tracing.py`·`prompts.py`와 같은 규칙이다. Langfuse 공개 키가 없으면 두 스크립트는
아무것도 안 하고 끝낸다. `test_analysis_quality.py`는 키와 무관하게 지금처럼 돈다
(`analyze` fixture가 콜백을 붙이지만 키 없으면 빈 목록이라 trace가 안 생긴다). 즉 이번
작업은 키가 있는 사람에게만 새 경로를 열고, 나머지는 완전히 그대로다.

## run 이름에 프롬프트 버전을 넣는다

델타를 보려면 두 실행이 이름으로 구분돼야 한다. 분석은 섹션 3개(개요·할일·인사이트)를
각각 다른 프롬프트로 돌리므로 버전이 셋이다. 실행 직전에 세 production 프롬프트의 버전을
조회해 run 이름을 `analysis-v{개요}.{할일}.{인사이트}`로 만들고, 세 버전을 실행 metadata에
문자열로 함께 남긴다. `resolve_prompt`가 이미 쓰는 `PromptClient.version`을 그대로 읽는다.

프롬프트를 UI에서 고치면 production 버전이 오르고, 다음 실행은 이름이 달라져 이전 실행과
자동으로 나란히 놓인다.

## 일부러 안 하는 것

- **챗봇 eval의 데이터셋 실행 이관.** 이번 스코프 밖이다. 챗봇 케이스는 이미 7건 있고
  (`tests/eval/chat_data/`), 나중에 여기와 **같은 패턴**으로 옮긴다. 챗봇 골든셋을
  데이터셋으로 올리고, `run_chat`을 task로, 챗봇 규칙을 evaluators로 감싸면 된다.
- **LLM-as-judge.** `docs/llmops/eval.md`가 roadmap 트리거로 미뤘다. 규칙으로 못 잡는
  품질 문제가 실제로 나올 때 붙인다.
- **CI 자동 실행.** 과금이라 수동 실행만 유지한다. `docs/llmops/eval.md`의 "CI에 넣지
  않는다"를 그대로 따른다.
- **챗봇 최소 3건 요구사항.** 이미 충족됐다 (scope별 note 4·workspace 2·mixed 1).

## 설계에서 바꾼 것과 근거

이슈가 제안한 방향은 "`analyze` fixture가 `item.run()` context manager 안에서 분석을
돌리고, pytest hook으로 규칙 pass/fail을 trace에 boolean 스코어로 기록"이었다.
**이 방향은 못 쓴다.** `item.run()`은 Langfuse Python SDK v3의 API이고, 이 레포가 쓰는
v4(`langfuse>=4.14.1`)에서 **제거됐다** (`DatasetItemClient.run()` removed). 공식 v3→v4
가이드가 대체 경로로 `dataset.run_experiment(task=..., evaluators=[...])`를 지목한다.
이게 v4에서 데이터셋 실행을 만드는 유일한 지원 경로다.

바뀐 점의 결과.

- 데이터셋 실행은 pytest 안이 아니라 별도 수동 스크립트(`run_analysis_eval.py`)가 만든다.
  pytest 게이트는 그대로 두고(변경 없음) 새 경로를 옆에 붙인다.
- pytest hook 대신 `run_experiment`의 evaluators가 스코어를 붙인다. 규칙 로직은
  `analysis_rules.py` 한 곳에서 게이트와 평가자가 공유한다.
- boolean 대신 numeric 0/1 스코어를 쓴다. 델타 비교가 더 깔끔하고 v4가 확실히 지원한다.

## 되돌리는 조건

- Langfuse가 데이터셋 실행에 특정 버전 고정을 지원하면(현재 "곧 추가" 로드맵) run 이름
  대신 버전 고정을 쓴다.
- 챗봇 eval을 옮길 때 규칙 공유 구조가 안 맞으면 evaluators를 챗봇용으로 따로 판다.
- 규칙이 통과하는데 사람이 보기에 나쁜 요약이 나오면 judge를 붙인다 (`eval.md`와 동일).

## 확인한 SDK 사실 (v4, `langfuse>=4.14.1`)

- `create_dataset(name, description, metadata)` — 이름이 프로젝트 내 유일. 같은 이름 재호출은
  멱등.
- `create_dataset_item(dataset_name, id=, input=, expected_output=, metadata=, status=)` —
  `id` 지정 가능. 같은 `id` 재업로드는 upsert(마이그레이션 쿡북이 source id 보존으로 사용).
  케이스 이름을 `id`로 쓴다.
- `dataset.run_experiment(name=, run_name=, description=, task=, evaluators=[], run_evaluators=[], max_concurrency=, metadata=)`
  — Langfuse 호스팅 데이터셋이면 데이터셋 실행을 자동 생성. task는 async 가능
  (`def task(*, item, **kwargs)`, `item.input`·`item.expected_output`·`item.id` 노출).
- evaluators: `def ev(*, input, output, expected_output, metadata, **kwargs) -> Evaluation`.
  `from langfuse import Evaluation`, `Evaluation(name=, value=, comment=)`. value는 numeric.
  평가 결과가 실행의 trace에 스코어로 붙어 UI 실행 비교에 나온다.
- trace 링크: `run_experiment`가 아이템마다 trace를 만들고 스코어를 자동으로 붙인다.
  분석 내부 LLM 호출은 LangChain `CallbackHandler`(v4는 `propagate_attributes` 내부 사용)가
  같은 전역 클라이언트·OTEL 컨텍스트를 타면 아이템 trace 아래로 중첩된다.

## 확신이 덜한 자리

- **중첩.** 분석의 `CallbackHandler` 생성 span이 `run_experiment`가 연 아이템 span 아래로
  실제로 중첩되는지는 구현에서 실측해야 한다. **중첩이 안 돼도 목표는 선다.** 스코어는
  아이템 trace에 붙고 실행 비교·델타는 그대로 동작한다. 중첩은 generation까지 파고드는
  편의일 뿐이다. 안 되면 그대로 두고 후속으로 남긴다.
- **평가자의 "해당 없음" 반환.** 규칙이 `None`(스킵)일 때 evaluator가 스코어를 안 남기는
  방법을 구현에서 확정한다. 후보는 빈 리스트 반환 또는 `Evaluation(value=None)`.
  둘 다 문서에 근거가 있어 실측으로 고른다.
