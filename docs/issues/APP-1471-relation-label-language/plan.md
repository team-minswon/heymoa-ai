# 관계 라벨 언어 반영 구현 순서

- 이슈: [APP-1471](https://linear.app/minswon/issue/APP-1471)
- spec: docs `docs/app-1471/relation-label-language:projects/PRO-66-웹-국제화/spec/APP-1471/spec.md` @ `89262644`
- 프로젝트 브랜치: 없음. `pro-66/웹-국제화`는 APP-1298과 함께 이미 `dev`에 rebase로 들어갔고(`386a84bda`), 그 뒤 `dev`보다 4커밋 뒤처졌다. 낡은 PRO 브랜치를 base로 쓰지 않는다
- APP 브랜치: `fix/app-1471/relation-label-language` ← `dev`
- 병합: `dev`로 PR, squash. 검사 넷과 짝 검사를 통과한 뒤
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 어긋나지 않는다. `relation-events` 요청의 `label`은 비지 않은 문자열이고 `reason`은 선택이다(`infrastructure/server/schemas/`의 `RelationEventBody`, server `RelationEvent.kt`). 값의 언어는 계약이 정하지 않는다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 10-29 짝 스택 실측의 `relation_events` 행을 직접 읽었다. 영어 8회의 출력 중 한글은 이 두 칸뿐이었다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | `save_all` 호출자는 `relation_link.py`·`relation_rejudge_service.py` 둘이다. 후자는 운영 조립에 없고 `tests/unit/application/relations/test_rejudge.py`만 쓴다. `RelationLinkSteps` 생성은 `container/live_lanes.py`와 단위 테스트 둘(`test_relation_steps.py`·`test_relation_languages.py`), `HttpRelationLedger` 생성은 `live_lanes.py`·단위 테스트·`tests/e2e/pair/test_relation_ledger.py`다. 마이그레이션 없음 |
| 되돌리기 | 복구 비용은 얼마인가 | 코드 revert 하나다. 원장에 쌓인 영어 사건은 남지만 서버는 라벨을 해석하지 않는다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | 열린 질문이 없다. 첫 spec(`8cec9ea1`)의 「결정의 이유」 특례 제거는 기각 판정 키를 바꿔 되돌렸다(`89262644`) |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `src/heymoa/infrastructure/policies/code_texts.py` | 영어 필수 코드 문구 목록 | 관계 칸마다 `code/live/relation_label/{field}`를 요구한다. 칸 목록은 `_LIVE_CHECKS`를 같이 쓴다 |
| `src/heymoa/infrastructure/policies/phrases/en.yml` | 영어 문구 | 관계 라벨 일곱 줄 |
| `src/heymoa/infrastructure/policies/loading.py` | 영어 묶음에서 채팅 진행 줄을 바꾼다 | 같은 자리에서 관계 정책의 `label`·`evidence`를 영어 문구로 바꾼다 |
| `src/heymoa/application/policies/relations.py`·`relations.yml` | 근거 관계 사유가 코드 상수 | `RelationRule.evidence` 선택 칸. 근거 관계만 「결정의 이유」 |
| `src/heymoa/application/services/live_link/relation_link.py` | 관계 정책 하나, 근거 관계 사유 특례 | 언어별 관계 정책 표를 받아 노트 언어로 고른다. 사유는 정책의 `evidence`, 없으면 라벨 |
| `src/heymoa/application/interfaces/relations.py` | `save_all(note_id, cycle_key, events)` | `language`를 받는다. 라벨을 고르는 데 쓴다고 docstring에 적는다 |
| `src/heymoa/infrastructure/server/relation_ledger.py` | 관계 정책 하나 | 언어별 관계 정책 표, `save_all`의 언어로 라벨을 고른다 |
| `src/heymoa/application/services/relations/relation_rejudge_service.py` | `save_all` 호출 | `RejudgeRequest.language`(없으면 한국어, 실시간 snapshot과 같은 기본)를 넘긴다 |
| `src/heymoa/infrastructure/container/live_lanes.py` | 정책 하나를 두 곳에 넘긴다 | `choices`에서 언어별 관계 정책 표를 만들어 넘긴다. 언어가 하나뿐인 조립이면 그 정책을 두 언어에 쓴다 |
| 단위 테스트 | | 위 생성자·호출 변경을 따라가고, 영어 라벨·사유·키 누락 기동 실패를 더한다 |

언어별 관계 정책 표는 application이 `Mapping[Language, RelationPolicy]`로 받는다. 두 언어를 모두 갖췄는지는 조립(`live_lanes.py`)이 채워 넘기고, 받는 쪽은 다시 검사하지 않는다.

## 순서

### 1. 영어 관계 라벨 문구와 기동 검사

- 바꾸는 것: `code_texts.py`·`en.yml`·`loading.py`
- 검증: `uv run pytest tests/unit/infrastructure/policies -q`
- 되돌리기: 이 커밋만 revert 하면 된다. 아직 읽는 곳이 없다

### 2. 관계 걸음과 원장이 노트 언어로 라벨·사유 고르기

- 바꾸는 것: `relation_link.py`·`relations.py`(port)·`relation_ledger.py`·`relation_rejudge_service.py`·`live_lanes.py`와 단위 테스트
- 검증: `uv run pytest tests/unit/application/live_link tests/unit/application/relations tests/unit/infrastructure/server -q && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter`
- 되돌리기: 이 커밋만 revert 하면 1단계 상태로 돌아간다

### 3. 짝 스택에서 영어 노트 확인

- 바꾸는 것: 코드 없음
- 검증: 이 브랜치로 ai 이미지를 구워 실측 스택(OpenRouter)에서 영어 AMI 회의 하나를 흘리고, 그 노트의 `relation_events`의 `label`·`reason`에 한글이 없는지, 한국어 노트 하나는 라벨이 그대로인지 본다. 그리고 `uv run pytest -m "pair and not eval"`
- 되돌리기: 해당 없음

## 마지막 관문

2단계 뒤, PR 전에 검증 줄 전문을 한 번 돌린다. CI가 같은 것을 다시 돈다.

## 안 하는 것

- 회의 뒤 프로젝트 관계 라벨(`domain/value_objects/project_relation.py`). spec 「범위 밖」
- `RelationPolicy`를 언어별 파일로 나누기. 라벨 말고는 두 언어가 같은 값이다
