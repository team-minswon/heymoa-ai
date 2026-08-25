# APP-466 codex 리뷰 기록

## 회차 1 — 2026-08-25 — HEAD `58c6fa1` — 범위: 전체(base `feat/app-452/context-classifier` 대비)

지적 2건 (P1 1 · P3 1). 수용 2 / 반려 0. **남은 P1·P2: 0건**

| 심각도 | 위험도 | 무엇 | 어디 | 처리 |
|---|---|---|---|---|
| P1 | blast | 계약 preflight 없이 설정 하나로 worker가 기동 | `container.py:178-180` | fail-closed sentinel 추가 |
| P3 | local | 인수인계 문서가 log의 식별자 보존을 잘못 설명 | `implementation-and-verification.md:145` | 문서를 구현에 맞춤 |

### P1 — 계약 pin 전 기동 차단

`_start_live_dispatch`가 `live_context_enabled`만 보고 worker를 띄웠다. plan Task 6이
"Task 7 전에는 enabled startup을 fail-closed sentinel로 거부한다"고 적었는데 그 sentinel이
코드에 없었다. `LIVE_CONTEXT_ENABLED=true`로 기동하면 pin되지 않은 APP-451/453 endpoint를
바로 읽고 쓴다.

`infrastructure/server/live_contract.py`에 `SUPPORTED_SERVER_CONTRACT_SHA`(현재 `None`)와
`require_pinned_server_contract()`를 두고, worker를 만들기 전에 부른다. Task 7에서
생성 artifact를 pin하면 그 SHA를 채워 게이트가 열린다.

**기존 테스트가 이미 어긋나 있었다.** `test_server_생성_계약을_pin하면_worker를_background로_시작한다`는
이름이 pin을 전제하는데 정작 플래그만 켰다. 이름이 약속한 선행 조건을 코드가 검사하지 않아서
통과하던 것이다. 이제 실제로 SHA를 pin하고, pin 없이 켜면 거부되는 것을
`test_계약을_pin하기_전에는_enabled_기동을_거부한다`가 본다. sentinel 호출을 주석 처리하면
`_unreachable_worker`가 불려 실패하는 것을 확인했다.

### P3 — 문서를 구현에 맞춤

문서는 "log/metric에 note/run/hash/range를 싣지 않는다"고 했지만
`LiveDispatchObserver._report()`는 note마다 `note_id`·`run_key`·`from_sequence`·`to_sequence`를
INFO 로그에 남긴다. metric label에는 실제로 안 싣는다.

**구현이 맞다고 보고 문서를 고쳤다.** transcript·모델 payload·exception message·candidate
내용은 log에도 metric에도 안 싣는다는 부분은 그대로다. 식별자는 상관 추적에 필요하고 내용이
아니라서 log에만 남긴다. 개인정보 판단이 걸린 자리라 반대로 정하려면 이 결정을 뒤집으면 된다.

## 남은 것

- Task 7: APP-451/453 생성 OpenAPI artifact pin과 배포 revision preflight
- 승인·API key가 있을 때 과금되는 `-m eval` 공개 smoke
- 부모 APP-452가 `dev`로 갈 때 전체 범위 회차 1회
