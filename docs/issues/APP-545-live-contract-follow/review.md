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

## 회차 2 — HEAD `9a4b072a` — 범위: 전체(pro-45 대비), 관문

첫 시도는 파일을 하나씩 다 열다가 10분 상한에 걸려 판정 없이 끝났다. diff 위주로 보라고 지시해 재시도.

남은 P1·P2: **1 → 0** (수용)

| 등급 | 자리 | 판정 |
|---|---|---|
| P1 blast | `resolve.py` 가 변경(의미 단위)만 7 로 제한하고 drop 을 위에 얹어 `deltas + drops` 가 8 이 될 수 있다. 서버는 합계 7 초과를 DELTA_COUNT_EXCEEDED 로 전체 거절 (`ApplyTranscriptAnalysisRunHandler:127`) | **수용.** `resolve_output` 에서 합계를 자른다. 넘치는 것은 drop 뿐이고 앞에서부터 남긴다 |

## 회차 3 — HEAD `ccdd16e6` — 범위: 전체(pro-45 대비), 관문

남은 P1·P2: **2 → 0** (전부 수용)

| 등급 | 자리 | 판정 |
|---|---|---|
| P1 blast | `recover_run` 이 GET 의 422 `CONTEXT_APPLY_INVALID` 를 REJECTED_INVALID 종결로 번역. 회수 계약의 응답은 200·404·401 뿐이라 계약 위반을 배치 포기로 삼킴 | **수용.** 회수에서 `terminal_result` 호출을 빼고 `read_success` 가 lane 을 세운다 |
| P2 local | `RunBody.rejection_reason = None` 기본값이 필드 누락을 허용 | **수용.** 기본값 제거. null 가능하지만 필수 |

## 회차 4 — HEAD `b5ec237c` — 범위: 전체(pro-45 대비), 관문

남은 P1·P2: **0**. 리뷰어가 새 실시간 계약 경로의 단위 테스트 207건을 직접 돌려 확인했다.

**병합 관문 통과.** 회차가 셋을 넘은 이유: 세 회차가 각각 다른 자리(RESOLVE 파생 → deltas 합계 → 회수 GET)의 서버 계약 위반이었고 같은 자리의 재귀는 없었다.
