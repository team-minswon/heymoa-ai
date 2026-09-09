# APP-565 리뷰 회차

PR #154 (`feat/app-565/graph-retriever` → `pro-34/meeting-results-project-links`, base `018ed8a1`).
작성 Claude, 리뷰 Codex CLI. 회차 전문은 PR 코멘트에 있다. 1~3단계 범위이고 4~6단계는
APP-563 계약 뒤 후속 PR 에서 회차를 이어 적는다.

| 회차 | HEAD | 범위 | 결과 | 남은 P1·P2 |
|---|---|---|---|---|
| 1 | `ea84f4c7` | 전체 | P2 1건 — 페이지 중간에 상한으로 멈추면 도달 깊이가 한 단계 작음 (`services/knowledge_graph.py`) | 1 |
| 2 | `9cabf55b` | 전체 | P1·P2 없음 | 0 |
| 3 | `84d24e8b` | 전체 | P1·P2 없음. 2회차 뒤 사용자 결정(깊이 상한 초과는 거절 대신 상한까지 읽기, `069827be`)이 들어가 다시 돌림 | 0 |

수용: 1회차 P2. 읽기 시작한 단계를 세도록 `_reached_depth()` 로 고쳤다(`9cabf55b`).
반려: 없음.
후속(P3 아님, 기록만): tester 가 적어 둔 "관계 없는 시작 항목은 결과 `items` 에 남지 않는다"
는 의도된 동작이고, 4단계 도구 출력에서 시작 항목을 요청 쪽에서 채워 보여야 한다.

## 4~6단계 (후속 PR, base `pro-34` = `93dbdac3`)

작성 Claude, 리뷰 Codex CLI(`codex review`, diff-first). 독립 tester 9건 추가·1건 삭제(`a8c9ae47`·`c36a2835`).

| 회차 | HEAD | 범위 | 결과 | 남은 P1·P2 |
|---|---|---|---|---|
| 1 | `2ef236d1` | 전체(93dbdac3…HEAD) | P2 3건 — ① 번호표가 턴마다 초기화돼 이력의 `notes_read(note="N1")` 과 승인 재개가 다른 회의록을 가리킴 (`runtime.py`) ② 목록 이어 읽기 `after` 에 다른 프로젝트의 K 번호가 그대로 조회에 들어감 (`tools/project_knowledge.py`) ③ 렌더 예산에 잘린 그래프가 `partial=false`, 관계 0개인 빈 그래프도 성공 (`rendering/knowledge_graph.py`) | 3 |

수용: 1회차 P2 셋 전부.
① 번호표를 대화 단위로 — `ChatReferences.to_state/merge_state`, state 키 `REFERENCES`, `orchestrator/model` 이 지난 표를 깔고 통째로 다시 씀. checkpoint 를 따로 읽지 않고 노드가 받는 state 로 깔며, 직결 도구는 늘 이 노드 뒤에 돌아 같은 표를 봄.
② `cursor.project_id != project_id` 면 HTTP 전 `INVALID_REQUEST`.
③ 렌더가 관계를 뺐으면 `partial=true`, 하나도 못 실으면 `GRAPH_TOO_LARGE`.
반려: 없음.
| 2 | `f77ddd39` | 수정 diff + 전체 | 1회차 셋 반영 확인. P2 1건 — 사용자 문장의 `@[제목](noteId:…)` 멘션을 번호로 안 바꿈 (`rendering/notes.py`) | 1 (반려) |

반려: 2회차 P2. 그 멘션 표기는 어느 계약에도 없다 — 채팅 접수는 `message` 와 `noteIds` 뿐이고 web·server 는 문장 안에 id 를 만들지 않는다. 4e 가 그 문단을 "죽은 규칙" 으로 지웠고(`d0095767`) 처리 코드는 원래 없었다. 사용자가 회의록을 지목하는 경로는 `noteIds` 범위이고 리트리버가 `### [N1] 제목` 으로 싣는다. 손으로 적은 TSID 는 전에도 서버 404 였고 지금은 `UNKNOWN_NOTE` 가 목록으로 돌려보낸다.
| 3 | `e8b0ad1a` | 전체 | 2회차 반려에 동의. P2 1건 — 개념 요약의 승인 출처가 TSID 그대로라 번호만 받는 상세 도구로 못 이어짐 (`rendering/project_knowledge.render_summary`) | 1 |

수용: 3회차 P2. `render_summary` 가 출처의 항목·근거에 요약이 만들어진 승인 버전으로 K·E 번호를 매긴다.
| 4 | `fb6e2ef6` | 수정 diff + 전체 | P1·P2 없음. 합의 | 0 |
| 5 | `325858bd` | 수정 diff + 주변 | 합의 뒤 서버 대조로 찾은 수정(표시 이름 `requestedBy` 로 리트리버가 턴을 죽이던 것) 판정. P1·P2 없음 | 0 |
| 6 | `b1c0b9bf` | 수정 diff + 주변 | 서버 spec(APP-568 @ d035cd5) 대조 수정 판정. P2 1건 — 어댑터의 분할 재조회가 코어의 조회·시간 예산을 우회 (`server/knowledge_graph.py`). `max_reads=1`·`page_limit=1` 에서 HTTP 3회인데 `reads=1` | 1 |
| 7 | `1d7b94c0` | 수정 diff + 주변 | 6회차 반영 확인. 중복 병합·잘림 뒤 종료·조각 중간 도달 깊이·`max_reads` 갇힘에 결함 없음. P1·P2 없음 | 0 |

수용: 6회차 P2. 분할을 코어 `_TraversalProgress` 로 옮겼다 — port 는 커서 대신 `truncated`, 코어가 조각 줄로 읽고 잘리면 반으로 갈라 되돌리며 읽기마다 조회로 센다. 항목 하나가 잘리면 받은 만큼 싣고 RELATION_LIMIT, 그 항목은 unread. 어댑터의 INPUT_TOO_LARGE 판정은 지웠다(`1d7b94c0`).

서버 대조(2026-09-10): 채팅 접수는 `requestedBy` 에 표시 이름, 지식 조회는 사용자 TSID. 계약 요청은 APP-568 댓글. 그 전까지 `project.knowledge` 도구는 운영에서 `INVALID_REQUEST` 로 끝난다.
