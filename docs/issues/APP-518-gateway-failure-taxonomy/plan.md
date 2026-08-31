# 실패 갈래를 먼저 넓히고, 잔액 worker를 얹는 순서

- 이슈: [APP-518](https://linear.app/minswon/issue/APP-518)
- spec: docs `docs/app-518/gateway-failure-taxonomy:projects/PRO-42-OpenRouter-게이트웨이-이관/spec/APP-518/spec.md`
  — **spec PR [docs#42](https://github.com/team-minswon/docs/pull/42) 미머지.** 구현 완료 시점에 머지하고 브랜치를 지운다
- 프로젝트 브랜치: `proj-42` ← `proj-33` (PRO-42는 proj-33 → dev 병합 전에 proj-33으로 합류한다)
- APP 브랜치: `fix/app-518/gateway-failure-taxonomy` ← `proj-42`
- 병합: APP → `proj-42`는 squash, `proj-42` → `proj-33`은 rebase
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## 합의된 구현 방식 (grill 확정)

- 경보 채널은 기존 관측 스택 — gauge 지표 + 임계 하향 **교차 1회** ERROR 로그. 외부 발송 없음
- 임계·주기는 설정값. 게이트웨이 키가 설정에 없으면 worker가 돌지 않는다

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 발행한 약속과 어긋나나 | 어긋나지 않는다 — heymoa 내부 계약 무관, OpenRouter 응답 소비만 |
| 실측 | 근거 숫자가 실측인가 | 실측 없음(전환 전). 402·503·403 의미는 PRD가 게이트웨이 문서에서 확인한 값 |
| 경계 | 호출자·더블 확인했나 | `is_llm_auth_failure`·`is_retryable_llm_failure` 호출자는 재시도 정책 자리들 — 그대로 두고 갈래만 넓힌다. worker는 `workers/` tick 패턴, 배선은 `container/` |
| 되돌리기 | 복구 비용 | 분류 커밋·worker 커밋 각각 revert 가능. 데이터 없음 |
| 사람에게 물은 것 | 열린 질문 | 없음 — 임계 숫자·moderation 노출은 이슈가 의도적으로 연 것 |

## 무엇을 건드리나

| 파일 | 지금 | 바뀌는 것 |
|---|---|---|
| `src/heymoa/infrastructure/llm/failures.py` | 갈래 둘(auth 401·403 / 재시도 408·409·429·5xx) | 402=잔액 소진, 503=라우팅 설정 실패(재시도 집합에서 제외), 403은 응답 오류 본문으로 권한/moderation 가름. 원본 상태 코드 동반 기록, moderation 입력 조각 비기록 |
| `src/heymoa/infrastructure/config/settings.py` | — | 게이트웨이 잔액 조회 키·주기·임계 설정값 |
| `src/heymoa/infrastructure/workers/` + `external/` | tick worker 선례 | 잔액 조회 worker(키 없으면 미기동) + 잔액 HTTP 어댑터는 `external/` |
| `src/heymoa/infrastructure/observability/` | meter 선례 | 잔액 gauge + 교차 1회 ERROR |
| `src/heymoa/infrastructure/container/` | 조립 | worker 배선 (di.md — 조립은 여기서만) |

## 순서

### 1. 실패 갈래 확장 — 402·503·moderation

- 검증: `uv run pytest tests/unit -k "failure"` + 검사 넷
- 되돌리기: 이 커밋만 revert

### 2. 잔액 worker와 경보

- 검증: 신규 worker 테스트 — 키 없음=미기동, 교차 1회, 조회 실패 격리
- 되돌리기: 배선 커밋 revert

## 마지막 관문

검증 전문 한 번 통째로. pair·eval 무관(외부 호출은 전부 대역).

## 실패 경로 — tester 표적

- 402·503이 재시도로 반복되지 않는가, 403 가름이 응답 모양 밖에서 옛 갈래로 안전 낙하하는가
- moderation 차단 재현 시 입력 원문이 로그·예외 문자열 어디에도 없는가
- 잔액 조회 실패가 worker 주기를 못 죽이는가, 경보가 교차마다 정확히 1회인가(진동 포함)

## 안 하는 것

- 호출 경로 변경(APP-519·520), usage 재연결(APP-521), 사용자 노출 문구(미정)
