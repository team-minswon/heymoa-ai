# APP-775 실시간 관계를 분류와 별도 흐름으로

빅 스텝 갈래 D. 이슈별 spec 없이 이상적 구조로 전면 구현하고, 통합 뒤 크게 시험한다(사용자 방침).
설명은 [`docs/design/live-lane.md`](../../design/live-lane.md) 「관계 흐름」이 정본이다.

```mermaid
flowchart LR
    S[관계 단계 셋으로 쪼개기<br/>begin · ask · finish] --> G[그래프<br/>모으기 → Send 판정 → 반영]
    G --> R[흐름 서비스<br/>신호 · 폴링 · single-flight]
    R --> C[cycle·색인 작업에서 관계 떼기]
    R --> O[워커 · 관측 · 조립]
    C --> D[설계 문서]
    O --> D
```

## 결정

| # | 결정 |
|---|---|
| 1 | 분류 시도는 적용·단위 기록 뒤 바로 닫고, 그 뒤 관계 흐름에 신호만 준다(`cycle.py::_settle`) |
| 2 | 관계 흐름은 LangGraph 그래프(`RelationFlow` port 뒤). 노드는 `build_relation_cycle`·`RelationStage.begin/ask/finish` 만 부른다. 판정 동시 상한은 `relation_max_concurrency` |
| 3 | 시작은 적용 직후 신호(적용 전 스냅숏·원장 변경)와 폴링(`find_unjudged_notes` → 스냅숏 다시 읽기, 변경 없음) |
| 4 | 같은 회의는 이 프로세스에서 하나만 돈다. 도는 동안 온 신호는 대기열 없이 회의별로 합쳐 두고(같은 명제의 변경은 마지막 것, 앞 신호에만 있던 명제는 닫힌 것으로 남김) 실행이 끝나면 한 번 더 돌린다. 도는 동안 온 폴링은 건너뛴다. 지표는 `relation_flow.coalesced`·`skipped` |
| 5 | 판정 실패·시간 초과는 그 도착의 관계 없음. 재시도 없음, 사유는 `relation_judge_failure` 지표. `relation_timeout_seconds` 는 흐름 전체가 아니라 호출 하나의 상한으로 뜻을 바꿨다 |
| 6 | 끝난 회의의 남은 도착은 색인 작업 대신 폴링이 잇는다. `relation_catchup_rounds` 삭제 |
| 7 | `LiveProgress.relation_judged` 삭제. cycle 이 더는 읽지 않는다(칼럼은 그대로) |
| 8 | 색인은 열렸다는데 다시 읽은 스냅숏에 없는 명제는 판정받은 것으로 적는다. 안 적으면 폴링이 매번 집는다 |
| 9 | Langfuse 는 그래프 run 하나에 callbacks(`live-relations`). 조립의 tracing 을 `container()` 가 한 벌 만들어 나눈다 |

**게이트 두 벌(`gate`·`gate_with_relations`).** 작은 게이트를 둔 까닭은 지연이 아니라 관계 커버리지였다
([ADR 2026-09-29](../../decisions/2026-09-29-live-batch-gate-without-relations.md)). 분리 뒤 관계 흐름의 빈도는
배치가 아니라 신호·폴링이 정하므로 그 까닭이 그대로 남는지 모른다. 지우지 않고, 통합 뒤 재생에서 두 게이트의
관계 수·명제 수를 같은 회차 수로 대 보고 정한다.

## 바꾼 파일

| 층 | 파일 |
|---|---|
| application | `dto/relations.py`(`RelationCounts` 옮김·`failure_types`) · `interfaces/relations.py`(`RelationFlow`·`UnjudgedNote`·`find_unjudged_notes`) · `services/relations/stage.py` · `services/relations/flow.py`(새) · `services/live_dispatch/{cycle,service,indexing,reports}.py` · `dto/live/dispatch.py` · `policies/runtime.py` |
| infrastructure | `agent/live/relations/graph.py`(새) · `workers/live_relations.py`(새) · `observability/live_relations.py`(새) · `observability/{live_dispatch,live_index}.py` · `persistence/live/{repository,statements}.py` · `container/{__init__,lanes}.py` · `policies/heymoa.yml` · `infra/policies/pair.yml` |
| 시험 | `unit/application/live/dispatch/test_relations.py`(다시 씀) · `unit/application/relations/test_stage.py` · `unit/infrastructure/observability/test_live_relations.py`(새) · 조립·색인·관측 시험 정리 · `integration/test_live_context_persistence.py` · `replay/lane.py` · `load/process.py` |

## 남은 위험

- 합쳐 둔 신호는 메모리에만 있다. 프로세스가 죽으면 폴링이 도착만 잇고 그 끝점 변화는 잃는다 — 이것이 최악이다.
- 인스턴스 둘이면 같은 회의 흐름이 겹칠 수 있다. 이력 길이 검사(409)가 겹친 쓰기를 막고, 진 쪽은 실패로 끝나 다음 폴링이 잇는다.
