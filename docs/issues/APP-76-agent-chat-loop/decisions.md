# 무인 구간에서 제가 대신 정한 것

[`autonomous-run`](../../../harness/v001-2026-07-22/rules/autonomous-run.md) 규칙대로,
승인을 기다리지 않고 통과시킨 게이트를 전부 남깁니다.

| 게이트 | 제가 고른 것 | 왜 | 되돌리려면 |
|---|---|---|---|
| 계약 PR 병합 | [docs#2](https://github.com/team-minswon/docs/pull/2)를 병합했습니다 | APP-128이 Done인데 PR이 열린 채였습니다. `chatKind`가 `origin/main`에 없으면 계약 대조 테스트가 못 봅니다. 전부 추가·optional입니다 | `chatKind`를 계약에서 빼고 wire 스키마에서도 뺍니다 |
| 설계 승인 | `meeting` profile·도구·승인을 이 이슈에서 안 만듭니다 | 붙일 상대(APP-105·APP-107)가 없어서 만들면 죽은 코드가 됩니다 | APP-79에서 채웁니다. 구조는 안 뜯립니다 |
| 설계 승인 | 스트림 모드를 `messages` 하나만 씁니다 | `updates`를 같이 켜면 같은 텍스트가 두 경로로 들어와 어긋날 때 정할 근거가 없습니다 | `updates`를 켜고 최종 메시지로 `message_end.content`를 만듭니다 |
| 설계 승인 | `checkpointer.setup()`을 lifespan에서 부릅니다 | 상위 spec이 말한 배포 스텝이 아직 없습니다. 없는 스텝에 기대면 첫 요청에서 죽습니다 | 배포 파이프라인에 스텝을 만들고 lifespan 호출을 뺍니다 |
| 설계 승인 | `chatKind`를 받되 무시합니다 | `Wire`가 `extra="forbid"`라 안 받으면 요청이 400입니다. 쓸 곳(`meeting`)은 APP-79입니다 | APP-79에서 profile 분기에 씁니다 |
| 설계 승인 | E2E를 만들지 않습니다 | 실제 heymoa-server를 띄울 수 없습니다. 통합 테스트가 상한입니다 | server가 붙으면 E2E를 추가합니다 |
| 설계 승인 | DB URL에서 `+psycopg`를 떼는 함수를 둡니다 (설정을 안 늘립니다) | 같은 DB를 가리키는 설정이 둘이면 반드시 갈라집니다 | `CHECKPOINT_DATABASE_URL` 설정을 따로 만듭니다 |
| 리뷰 지적 처리 | checkpointer를 커넥션 하나에서 `AsyncConnectionPool`로 바꿨습니다 | `from_conn_string`은 커넥션 하나를 열고 재연결이 없어서, pg 재시작 한 번이면 프로세스가 사는 내내 채팅이 죽습니다 (리뷰어가 `pg_terminate_backend`로 재현) | 풀을 걷고 커넥션 하나로 되돌립니다 |
| 리뷰 지적 처리 | `saver.setup()` 실패를 삼키고 로그만 남깁니다 | DB 순간 장애에 헬스체크와 분석 접수까지 같이 죽으면 안 됩니다 | 배포 스텝으로 옮기고 lifespan 호출을 뺍니다 |
| 리뷰 지적 처리 | `workspaceId`를 optional로 내렸습니다 | 계약의 `required`가 `[message, scope]`뿐인데 우리가 더 엄격했습니다. `scope`에 맞는 대상만 검증합니다 | `../docs` 계약에서 `workspaceId`를 required로 올리고 여기도 되돌립니다 |

## 리뷰에서 나온 것

자체 리뷰어 판정 전문은 `.superpowers/sdd/task-1-review.md`에 있습니다 (판정: 조건부 통과, 지적 7).
전부 근거를 실행으로 확인한 것이라 일곱을 다 고쳤고, 그중 셋은 위 표에 결정으로 남겼습니다.

CI 실패도 하나 있었습니다. **워크트리에 복사한 `.env`가 CI 실패를 가리고 있었습니다** —
lifespan이 채팅용 LLM 클라이언트를 항상 만들게 되어 키 없는 CI에서 기동이 죽었는데,
로컬은 `.env`의 키로 통과했습니다. 이후로는 `.env`를 치우고 `TEST_DATABASE_URL`을 걸어
CI 조건을 재현한 뒤 검사를 돌립니다.
