# APP-922 교차 리뷰

작성 Claude · 리뷰 Codex CLI · PR #255 · base `pro-48/명제-관계-온톨로지-재정립`(`751d93ae`)

| 회차 | 대상 | 범위 | P1 | P2 | 수용 | 반려 | 남은 P1·P2 |
|---|---|---|---|---|---|---|---|
| 1 | `36bb6579` | 전체 | 1 | 1 | 1 | 1 | 0 |
| 2 | `74b6b019` | 전체 | 1 | 0 | 0 | 1 | 0 |
| 3 | `2e1bdbef` | 증분 `74b6b019..` (짝 검사 파일) | 0 | 0 | 0 | 0 | 0 |

## 1회차

- 수용 [P2][blast] 실패한 관계 흐름 뒤 합쳐 둔 신호가 물러남을 건너뜀 — `live_relation_service.py` `_run_isolated`. `40333c12`
- 반려 [P1][blocking] 더 새 판의 따라잡기가 쓰는 중이면 부분 색인으로 후보를 모음 — `project_index_sync_service.py`. `collect_targets` 는 색인을 그때의 현재로 읽도록 설계돼 있고(docstring), 따라잡기 직후 승인 버전이 오른 경우와 같은 결과다. 쪽 쓰기는 한 트랜잭션이라 항목 행이 반쯤 쓰이지 않고, 저장되는 오답이 없다. 최악은 새로 더해진 항목 일부가 후보에서 빠지는 것이다

## 2회차

- 반려 [P1][blocking] 옛 요청의 read 칸을 고정값으로 채워 재배달 때 snapshot 이 어긋남 — `meeting_archive.py` `_RETIRED_READ`. 지적의 재현(`transcriptRevision=1` 로 보관된 옛 요청)은 운영에서 생기지 않는다. 배포된 server(`dev`)는 APP-460 이후 늘 `transcriptRevision`·`speakerRevision`·`speakerSourceRevision` 을 null, `complete`·`consistent` 를 true 로 보낸다(`MeetingAnalysisPayloadFactory.kt:57-59`). `_RETIRED_READ` 가 바로 그 값이라 옛 요청의 digest·snapshot 은 그대로다

## 3회차

증분은 짝 검사 파일 하나다. P1·P2 없음. 2회차 전체 범위에서 남은 P1·P2 가 0 이라 합의로 닫는다.
