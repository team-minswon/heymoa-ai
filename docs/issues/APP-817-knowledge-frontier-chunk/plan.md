# APP-817 승인 지식 탐색 frontier 조각 나누기

## 원인

`GraphRetriever` 가 한 단계 frontier 를 통째로 한 조각으로 `GET /internal/v1/projects/{id}/knowledge/relations`
에 보냈다. 서버 `ExpandProjectKnowledgeRelationsService.requireWithinBudget` 은 `itemId` 가 설정 상한
(`application.yml` `max-frontier: 20`)을 넘으면 400 `BAD_REQUEST` 로 거절한다. 그래서 회의 뒤 분석
`stage=project_targets` 가 `KnowledgeReadError(INVALID_REQUEST)` 로 실패했다(운영 23건).

```mermaid
flowchart LR
    A[단계 frontier 45개] -->|고치기 전| B[한 요청 45개] --> C[서버 400]
    A -->|고친 뒤| D[20·20·5 조각] --> E[조각마다 읽기]
    E -->|그래도 400| F[반으로 갈라 다시 읽기]
    F -->|항목 하나도 400| G[실패로 올림]
```

## 고친 것

| 무엇 | 자리 |
|---|---|
| 서버 상한 `MAX_FRONTIER = 20`, `FrontierRead` 가 넘는 값을 거절 | `application/dto/knowledge_graph.py` |
| 정책 `max_frontier` (`le=MAX_FRONTIER`, 넘으면 기동이 막힘) | `application/policies/knowledge_graph.py`, `knowledge-graph.yml` |
| 단계 frontier 를 `max_frontier` 이하 조각으로 나눔 | `application/services/knowledge_graph.py` `_plan_chunks` |
| 400 `INVALID_REQUEST` 가 오면 조각을 반으로 갈라 다시 읽음(항목 하나면 그대로 올림) | 같은 파일 `narrow_rejected` |
| 가장 넓은 frontier·조각 수를 결과에 싣고 분포·로그로 남김 | `TraversalResult`, `observability/knowledge_graph.py` |

**`KnowledgeReadFailure` 에 예산 초과 종류를 새로 두지 않았다.** 서버는 예산 초과를 다른 형식 오류와 같은
`BAD_REQUEST` 로 답해서 어댑터가 둘을 가를 수 없고, 어댑터는 번역만 한다. 코어가 `INVALID_REQUEST` 를
조각 크기로 판정한다 — 여러 항목이면 갈라 보고, 한 항목이면 예산 탓이 아니므로 실패다.

채팅 지식 탐색 도구도 같은 코어(`GraphRetriever`)를 쓰므로 같이 고쳐진다
(`infrastructure/agent/chatbot/runner.py`, `infrastructure/container/analysis_lanes.py`).

## 되돌리는 조건

- 서버가 frontier 상한을 없애거나 이어 읽기 커서를 주면 조각 나누기를 걷는다
- 서버가 예산 초과에 별도 오류 코드를 주면 `narrow_rejected` 는 그 코드만 보게 좁히고,
  `KnowledgeReadFailure` 에 종류를 더한다
