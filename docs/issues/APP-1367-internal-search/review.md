# APP-1367 교차 리뷰

작성 Claude · 리뷰 Codex CLI(`codex review`) · PR #283 · 기준 `eb009a5b`(pro-68)

| 회차 | 범위 | 대상 | 지적 | 남은 P1·P2 |
|---|---|---|---|---|
| 1 | 전체 | `240214d8` | P2 1 | 0 (수용, `43af7cb1`) |

## 1회차

- **[P2][blocking] 안건·지식 검색의 DB 장애가 500 으로 나감** — 수용. 전사·명제 DAO 는 `error_mapped(UNAVAILABLE)`
  로 저장소 오류를 `SearchUnavailableError` 로 옮기는데 `AgendaIndexDao.find_similar` 와
  `ProjectKnowledgeDao.find_scores` 는 임베딩 실패만 옮겼다. 같은 대응표를 두 DAO 에 걸고, 시간 초과를
  내는 DB 대역으로 두 경로를 검사한다(`test_search_storage_failures.py`, 고치기 전 코드에서 2건 실패 확인).
  같은 종류를 코드 전체에서 찾았다 — 검색 경로가 부르는 포트 넷 중 나머지 둘(전사·명제)은 이미 옮긴다.
