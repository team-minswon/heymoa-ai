# APP-924 피어 리뷰

작성 Claude, 리뷰 Codex CLI(`codex review`). 기준 `94cd8368`(PRO-48 = dev).

| 회차 | 대상 | 범위 | P1 | P2 | P3 | 남은 P1·P2 |
|---|---|---|---|---|---|---|
| 1 | `60715f9d` | 전체(src·migrations·infra diff + tests 경로) | 5 | 1 | 0 | 0 (전부 수용, `23bb598e`) |

## 1회차 수용

| 지적 | 고친 것 |
|---|---|
| P1 관계 전진이 트랜잭션 셋이라 재실행 때 새 끝점 변화까지 지움 | `RelationProgress.record_relation_advance` 한 트랜잭션, 커서가 이미 끝이면 아무것도 안 바꿈 |
| P1 두 thread 를 `gather` 로 띄워 취소 때 기록이 끊김 | task group, thread 별 실패 격리 |
| P1 관계 스위치를 꺼도 끝난 회의에서 관계 thread 가 돎 | `LiveLinkService(relations_enabled=)`, 큐는 `relation_every=None` 이면 관계를 안 봄 |
| P1 모델 일시 장애를 다 쓰면 원래 예외라 소비됨 | 어댑터가 `LiveModelRetryableError` 로 올림(안건 settler 도) |
| P1 새 명제별 칸의 누락·중복을 받음 | 정확히 한 칸씩이 아니면 못 읽은 답으로 다시 부름 |
| P2 관측이 실행 수뿐 | thread 별 결과(applied·skipped·failed, resumed)·뒤처진 묶음 수 |
