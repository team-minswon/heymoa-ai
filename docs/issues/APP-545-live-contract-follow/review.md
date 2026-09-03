# APP-545 codex 리뷰 기록

plan.md 없이 시작한 이슈다(피어 세션이 어댑터 층부터 바로 구현). 설계 기록은
`docs/design/live-lane.md` 와 PR 본문이 갖는다. 회차는 아래에 쌓는다.

## 회차 1 — HEAD `c6f099cf` — 범위: 전체(pro-45 대비)

남은 P1·P2: **3 → 0** (전부 수용)

| 등급 | 자리 | 판정 |
|---|---|---|
| P1 blast | `derive_changes.py` 대상 중복 판정이 `existing` 만 세서 같은 질문을 RESOLVE 와 AMEND 가 같이 겨냥해도 통과. 서버 TARGET_DUPLICATED 로 전체 거절 | **수용.** `answers` 도 같이 센다 |
| P1 blast | 같은 질문의 답을 개수 제한 없이 합쳐 `results` 넷. 서버 계약은 1~3 | **수용.** `MAX_RESOLVE_RESULTS = 3` 을 domain 에, 넘으면 묶음을 버린다 |
| P1 blast | 답 하나가 탈락해도 앞서 받은 답으로 질문을 닫음. 나머지 답을 다음 주기에 못 되살림 | **수용.** 답 묶음은 통째로 받거나 통째로 버린다. 예산도 묶음 단위 |
