# APP-775 피어 리뷰

| 회차 | 리뷰어 | 대상 | P1 | P2 | 처리 |
|---|---|---|---|---|---|
| 1 | Codex gpt-6-sol (read-only) | PR #218 전체 diff | 1 | 0 | 받지 않음(아래) |

## 1회차 P1: 기본 원장을 DB 로 바꾸면 server 원장의 기존 관계 이력이 끊긴다

받지 않는다. 끊길 이력이 없다.

- heymoa-server `origin/dev` 에 관계 이력 API(`GET /internal/v1/notes/{id}/relation-events`)가 없다. 10-01 짝 검사에서 이 경로는 매번 404 였고, server 원장으로는 사건이 한 건도 쌓인 적이 없다
- 운영의 `LIVE_RELATIONS_ENABLED` 는 꺼져 있다(10-01 Loki 에 관계 흐름 로그 0건). 판정 완료 표시(`relation_judged`)가 붙은 명제도 없다

서버 API 가 생겨 server 원장에 이력이 쌓인 뒤 기본값을 다시 바꾸는 날에는 이관이 필요하다. 그 일은 APP-737(서버 원장 이전·재생)의 범위다.

남은 P1·P2 없음.
