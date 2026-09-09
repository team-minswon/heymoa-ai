# 전사 검색 히트를 한 줄로 — 구현 순서

- 이슈: [APP-544](https://linear.app/minswon/issue/APP-544)
- spec: 없음. 단독 버그라 사용자가 2026-09-09 세션에서 spec 을 생략하기로 정했다. 결정은 아래 「정한 것」
- APP 브랜치: `fix/app-544/search-hit-one-line` ← `dev`
- 병합: squash (PR, base `dev`)
- 검증: `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## 정한 것

| 물음 | 답 |
|---|---|
| 히트 본문의 개행을 무엇으로 잇나 | **빈칸.** 분석 lane 조각이 이미 빈칸으로 이어져 있어(`application/services/live/retrieval.py:43`) 두 lane 의 결과가 같은 모양이 된다. 화자 이름이 발화마다 앞에 붙어 경계는 읽힌다 |
| 어디서 접나 | 렌더 한 곳, `infrastructure/rendering/transcripts.py::hits`. 저장 쪽은 APP-538 이 건드리므로 여기서는 보이는 모양만 바꾼다 |
| 상한 절단(`catalog.py::clamp_result`) | 손대지 않는다. 행 단위 절단은 히트가 한 줄이면 히트 단위 절단과 같다 |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `src/heymoa/infrastructure/rendering/transcripts.py` | `hits()` 가 `hit.text` 를 그대로 f-string 에 넣는다 | 본문의 줄바꿈을 빈칸 하나로 접는다. 앞뒤 공백도 없앤다 |
| `tests/unit/infrastructure/rendering/test_transcripts.py` | `markdown()` 테스트만 있다 | `hits()` 테스트. 여러 줄 본문이 들어와도 결과 줄 수가 히트 수와 같다 |

## 순서

```mermaid
flowchart LR
    A[1. hits 가 개행을 접는다] --> B[2. tester 가 실패 경로를 더한다]
```

### 1. `hits()` 가 개행을 접는다

- 바꾸는 것: `hits()` 에서 `hit.text` 를 `" ".join(text.split())` 로 접는다. 테스트 하나 — 두 발화짜리 히트 뒤에 다른 노트의 히트가 와도 결과가 두 줄이고 둘째 줄이 둘째 노트 id 로 시작한다
- 검증: `uv run pytest tests/unit/infrastructure/rendering -m "not eval"`
- 되돌리기: 함수 한 줄이라 revert 로 끝난다

### 2. tester

- 빈 결과·한 줄 본문·`\r\n`·앞뒤 공백 같은 경계. 정상 경로는 1단계가 이미 덮었다

## 완료 기준과 검증의 짝

| 이슈의 완료 기준 | 무엇으로 확인하나 |
|---|---|
| 여러 발화 덩어리가 다음 히트와 붙지 않는다 | 1단계 테스트 |
| 모든 줄이 자기 회의를 달고 있다 | 결과 줄 수 == 히트 수 이면 모든 줄이 `- \`note_id\`` 로 시작한다 |
| 상한에 걸려도 주인 없는 조각이 없다 | `clamp_result` 는 행 단위이고 행 == 히트이므로 따로 검사하지 않는다 |

## 실제 모델 검증 (2026-09-09)

| 실행 | 코드 | 결과 |
|---|---|---|
| 검색 케이스 4개 (`tests/evaluation/chatbot`) | 수정 후 | 통과 |
| 새 케이스 `meeting-multiline-hit-keeps-note-boundary` | 수정 후 | 8/8 |
| 같은 케이스 | 수정 전 | 8/8 |

모델은 수정 전 렌더도 제대로 읽었다. 이 케이스는 회귀 가드이고 "수정 전이 깨졌다" 의 증거는 아니다.
이슈가 적은 실제 피해 자리(상한 절단으로 히트 중간이 잘리는 것)는 결과가 `tool_result_chars` 를
넘어야 생겨서 케이스에 없다.

같이 고친 것: `rule_search_hit` 이 `search_returns`(본문 토막)를 카드 요약에서 찾았는데, 조회 도구
카드에는 본문이 안 실려 항상 실패했다. 건수(`N건`)로 보게 바꾸고 `search_returns` 필드를 지웠다.
