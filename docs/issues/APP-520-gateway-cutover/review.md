# codex 리뷰 회차

병합 조건은 하나다 — **전체 범위 회차에서 `P1`·`P2` 0건.**

## 1회차 — 전체 범위

| | 수 |
|---|---|
| `P1` | 1 |
| `P2` | 0 |
| `P3` | 0 |
| 수용 | 1 |
| 반려 | 0 |

**[P1] 캐시 키에 라우팅 요구가 빠졌다** (`llm/registry.py`). 요구 기능이 다른 두 자리가
같은 클라이언트를 나눠 쓴다. 분석 섹션과 채팅 오케스트레이터가 같은 모델·강도이고
`max_retries`·`output_token_limit` 도 provider 목록도 같아서 키 튜플이 완전히 같은데,
`require_parameters` 는 자리의 요구에서 갈린다. 조립에서 먼저 만들어진 쪽을 나머지가
물려받아 채팅 도구 요청이 매 턴 404 가 된다.

**eval 이 이것을 못 잡는다.** 채팅 eval 하네스가 채팅 자리만 세워서 충돌이 안 나고,
충돌은 운영 조립에서만 난다. 이 이슈의 채팅 골든셋이 기준선과 같게 나온 이유도 그것이다.

`ddb2ca4` 로 고쳤다. 키에 값을 하나 더하는 대신 **키를 만드는 자리와 요청을 만드는 자리를
`ClientOptions` 하나로 합쳐서**, 키 밖의 값이 요청에 실릴 통로를 없앴다.

## 2회차 — 전체 범위

| | 수 |
|---|---|
| `P1` | 0 |
| `P2` | 1 |
| `P3` | 0 |
| 수용 | 1 |
| 반려 | 0 |

**[P2] 이관한 값이 계약 상한을 안 지킨다** (`policies/runtime.py`). `page_limit` 이
코드 상수에서 manifest 로 올라오면서 `gt=0` 만 남았다. 계약
(`contracts/specs/openapi3-server.yml`, `getContextCandidateOperations` 의 `limit`)이
`1..500` 인데 `501` 을 적은 manifest 가 기동을 통과하고, 활성 회의를 처음 처리할 때에야
그 회의가 `BLOCKED_CONTRACT` 로 선다. `2d215ab` 로 `le` 를 걸었다.

**같은 종류를 전부 훑었다.** 이 회차가 manifest 로 옮긴 값 중 계약·외부 API 가
상한·하한을 정한 것은 `page_limit` 하나뿐이었다. 대조한 자리와 판정은 아래와 같다.

| 값 | 판정 |
|---|---|
| `candidate_feed.page_limit` | 계약 `1..500`. **상한 없음 → 걸었다** |
| `streaming.keepalive_interval_seconds` | 이미 `le=15.0` |
| `analysis.limits.max_evidence` | 이미 `le=MAX_EVIDENCE` (계약 `maxItems: 3`) |
| `analysis.limits.max_items` | 콜백 `items` 에 `maxItems` 가 없다. 우리가 정하는 값이다 |
| `live.max_context_segments` | `contextFromSequence` 는 `minimum: 1` 뿐이고 상한이 없다 |
| `live.token_threshold` · `time_threshold_seconds` | 계약이 안 정한다. batch 줄 수는 `_capped` 가 40 줄에서 자른다 |
| `candidate_feed.embedding_batch` | 게이트웨이가 배치 상한을 계약으로 안 낸다. 근거 없는 벽을 안 세운다 |
| `indexing.max_chunk_size` | 임베딩 모델마다 달라서 고정 상한이 없다 |
| `database.*` · `tools.*` · `prompt_fetch.*` · 채팅 `limits.*` | 바깥이 정하는 값이 아니다 |

`ClassificationPolicy` 의 `max_deltas`(계약 `maxItems: 7`)와
`max_shortlist_items`(계약 `maxItems: 12`)는 계약과 짝이 맞지만 **manifest 로 안
나갔다.** 코드 상수라 운영이 못 바꾸고, 그래서 이 회차가 만든 구멍이 아니다.

## 남은 P1·P2

없다.

## 3회차 — 전체 범위

| | 수 |
|---|---|
| `P1` | 0 |
| `P2` | 0 |
| `P3` | 0 |

2회차의 P2 는 `2d215ab` 로 닫혔고 다시 안 나왔다. 새 지적 없음.

**병합 조건을 채웠다** — 전체 범위 회차에서 `P1`·`P2` 0건.
