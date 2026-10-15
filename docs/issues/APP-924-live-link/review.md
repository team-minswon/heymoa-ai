# APP-924 피어 리뷰

작성 Claude, 리뷰 Codex CLI(`codex review`). 기준 `94cd8368`(PRO-48 = dev).

| 회차 | 대상 | 범위 | P1 | P2 | P3 | 남은 P1·P2 |
|---|---|---|---|---|---|---|
| 1 | `60715f9d` | 전체(src·migrations·infra diff + tests 경로) | 5 | 1 | 0 | 0 (전부 수용, `23bb598e`) |
| 2 | `23bb598e` | 전체 | 2 | 1 | 0 | 0 (전부 수용) |
| 3 | `d39111cc` | 전체 | 2 | 1 | 0 | 0 (전부 수용) |
| 4 | `e2716b1a` | 전체 | 1 | 2 | 0 | 0 (P1 은 보고만 수용·재시도 반려, P2 수용) |
| 5 | `8ea5e795` | 전체 | 2 | 1 | 0 | 0 (전부 수용) |

## 1회차 수용

| 지적 | 고친 것 |
|---|---|
| P1 관계 전진이 트랜잭션 셋이라 재실행 때 새 끝점 변화까지 지움 | `RelationProgress.record_relation_advance` 한 트랜잭션, 커서가 이미 끝이면 아무것도 안 바꿈 |
| P1 두 thread 를 `gather` 로 띄워 취소 때 기록이 끊김 | task group, thread 별 실패 격리 |
| P1 관계 스위치를 꺼도 끝난 회의에서 관계 thread 가 돎 | `LiveLinkService(relations_enabled=)`, 큐는 `relation_every=None` 이면 관계를 안 봄 |
| P1 모델 일시 장애를 다 쓰면 원래 예외라 소비됨 | 어댑터가 `LiveModelRetryableError` 로 올림(안건 settler 도) |
| P1 새 명제별 칸의 누락·중복을 받음 | 정확히 한 칸씩이 아니면 못 읽은 답으로 다시 부름 |
| P2 관측이 실행 수뿐 | thread 별 결과(applied·skipped·failed, resumed)·뒤처진 묶음 수 |

## 2회차 수용

| 지적 | 고친 것 |
|---|---|
| P1 진행 중 회의는 색인 전에도 골라져 새 명제가 의미 축 없이 본 것으로 남음 | 관계 thread 는 색인돼 임베딩이 끝났거나 포기된 명제만 새 명제로 봄(`RelationProgress.find_ready_proposals`), 나머지는 다음 구간 |
| P1 `StorageTimeoutError` 가 다시 할 실패에서 빠짐 | 안건·관계 판정에 DB 연결 불가·시간 초과를 넣음 |
| P2 회의 끝 마무리 실패가 성공으로 보고됨 | `close:<오류 종류>` 로 tick 보고에 남김 |

## 3회차 수용

| 지적 | 고친 것 |
|---|---|
| P1 관계 커서가 끝인데 끝점 변화만 남은 채 회의가 끝나면 변화가 버려짐 | 큐가 남은 끝점 변화 수를 읽고(`pending_endpoint_changes`), 끝난 회의는 그것만 남아도 관계 차례 |
| P1 담당을 잃은 실행이 정상 종료로 보여 끝난 회의를 닫음 | thread 결과에 `lost_claim`, 그러면 닫지도 놓지도 않음 |
| P2 소비한 실패가 성공으로 집계됨 | 걸음 결과(`SettleStepDto`·`ApplyStepDto`·`RelationLinkDto.consumed`)에 오류 종류를 싣고 `outcome=consumed` 로 지표 |

## 4회차

| 지적 | 판단 |
|---|---|
| P1 cycle 이 끝점 변화를 적지 못하면 반응이 조용히 사라짐 | **보고는 수용, 재시도는 반려.** 시도는 이미 server 에 적용돼 닫혀 같은 변경을 다시 적을 원본이 없고, 적용 전에 적으면 적용 안 된 변경에 반응하게 된다. 기존 기록 실패와 같이 `endpoint_record_error_type` 으로 노트 보고·지표에 남긴다. 빠진 반응은 회의 뒤 분석이 본다 |
| P2 원장의 사건별 거절을 적용으로 보고 | 수용. 거절 사유가 있으면 `consumed=ledger_rejected:<사유>` |
| P2 커서가 이미 끝인 마무리는 반응한 끝점 변화를 못 지움 | 수용. 전진의 멱등 기준을 묶음 수가 아니라 구간 키(`relation_advance_key`)로 바꿈 |

## 5회차 수용

| 지적 | 고친 것 |
|---|---|
| P1 철회된 끝점은 적용 뒤 스냅숏에 없어 관계 무효화가 안 남 | 끝점 변화가 대상의 종류·적용 전 판을 같이 듦(`EndpointChangeDto`), 스냅숏에 없는 명제는 그 값으로 반응 |
| P1 쓸 것 없는 구간이 담당 확인 없이 전진 | 두 그래프 모두 전진 전에 항상 담당 확인 |
| P2 종료 취소 때 담당 놓기가 버려짐 | 놓기 작업을 취소가 와도 끝까지 기다린 뒤 취소를 올림 |
