# 문서 색인

무엇을 알고 싶은지로 찾는다. 폴더 이름으로 찾지 않는다.

> **이 파일은 목록이지 설명이 아니다.** 내용을 여기 옮겨 적으면 두 곳이 갈라진다.
> 한 줄 요약과 링크까지만 적는다. 목록이 실제 파일과 같은지를 대조하던 검사는
> v005에서 걷었으니 **문서를 더하거나 지울 때 여기도 같이 고친다.**
>
> `docs/issues/`는 여기 안 적는다. 이슈마다 폴더가 하나씩 늘어서 적는 순간 낡는다.
> 경로가 `docs/issues/APP-<번호>-<영문-slug>/`로 정해져 있으니 번호로 찾으면 된다.

## 질문으로 찾기

| 알고 싶은 것 | 어디 |
|---|---|
| 시스템이 어떻게 생겼나, 레이어와 폴더는 무엇인가 | [design/architecture.md](design/architecture.md) |
| 실시간 lane 이 어떤 순서로 돌고 어디서 상태가 바뀌나, 효율은 | [design/live-lane.md](design/live-lane.md) |
| 그래프 노드가 어떻게 이어져 있나, 어디서 멈추나 | [design/agent-graphs.md](design/agent-graphs.md) |
| 테이블과 마이그레이션 | [design/erd.md](design/erd.md) |
| 무엇이 앱을 띄우나, 배포는 어떻게 되나 | [design/serving.md](design/serving.md) |
| 예외를 어디서 잡나, 새 백그라운드 작업·HTTP 실패 응답은 어떻게 더하나 | [design/boundaries.md](design/boundaries.md) |
| 제품 코드로 실험을 돌리고 무엇을 남기나 | [design/experiments.md](design/experiments.md) |
| 실험에서 무엇이 나왔나, lane 마다 쌓인 연구 보고서 | [reports/](reports/README.md) |
| 무엇이 무엇을 막나, 어디가 과하고 어디가 비었나 | [design/gates.md](design/gates.md) |
| 출력 품질을 어떻게 재나 | [llmops/eval.md](llmops/eval.md) |
| 왜 그렇게 정했나, 언제 뒤집나 | [decisions/](decisions/) — 아래 표 |
| 지금 안 만드는 것과 만들 때의 신호 | [roadmap.md](roadmap.md) |
| 우리가 구현할 API·SSE 계약 | [`../docs/contracts/`](https://github.com/team-minswon/docs/tree/main/contracts) — 이 리포로 복사하지 않는다 |
| 이슈를 어떻게 진행하나 | [`harness/`](../harness/current/README.md)의 rules와 skills |
| APP-1160 조회·탐색 변경의 리뷰 범위와 수용/반려 | [issues/APP-1160-retrieval-stopping/review.md](issues/APP-1160-retrieval-stopping/review.md) |
| APP-1160 질문별 조회·Agent 맥락·그래프와 검증 범위 | [issues/APP-1160-retrieval-stopping/artifact.html](issues/APP-1160-retrieval-stopping/artifact.html) |
| 평가를 어떻게 돌리나 | [`tests/evaluation/README.md`](../tests/evaluation/README.md) |

## 폴더의 수명이 다르다

섞으면 안 고쳐도 될 것을 고치게 되거나, 고쳐야 할 것이 안 고쳐진다.

```mermaid
flowchart LR
    D["design · llmops<br/>지금 시스템이 어떻게 생겼나"] -->|코드가 바뀌면 같이| D
    C["decisions<br/>왜 그렇게 정했나"] -->|뒤집힐 때까지 산다| C
    I["issues<br/>그 이슈를 어떻게 판단했나"] -->|작업과 함께 굳는다| I
    A["archive<br/>이슈 체계 이전의 설계"] -->|안 고친다. 읽기만| A
```

## design — 지금 시스템

| 문서 | 무엇 |
|---|---|
| [architecture.md](design/architecture.md) | 3-서비스 구도, 우리가 여는 엔드포인트, 레이어와 모듈 배치, 설정 영역 |
| [live-lane.md](design/live-lane.md) | 폴링 → 배치 → 분류 → 필터·판정 → apply 의 흐름, 시도 로그와 대기 칸 재처리, 정책 스위치와 지표 |
| [agent-graphs.md](design/agent-graphs.md) | 회의 요약·안건 연결·명제 관계의 병렬 그래프와 채팅 그래프의 위상·상태 전이, 어디서 멈추나, 지금 빈 곳 |
| [erd.md](design/erd.md) | `transcript_units` · `candidate_index` · checkpoint 테이블, 마이그레이션 표 |
| [serving.md](design/serving.md) | uvicorn 단독을 고른 이유, 배포 종료 코드, 프롬프트를 배포가 같이 올리는 이유 |
| [boundaries.md](design/boundaries.md) | 안쪽은 올리고 경계 셋(어댑터 · HTTP 매핑표 · 백그라운드 `on_error`)에서만 잡기, 새 작업 더하는 법 |
| [gates.md](design/gates.md) | 편집·커밋·CI·리뷰·배포에서 막는 지점 전부, 우회로, 과한 곳과 빈 곳 |

## llmops — 품질과 비용

| 문서 | 무엇 |
|---|---|
| [eval.md](llmops/eval.md) | 규칙이 먼저이고 judge는 규칙이 못 보는 층에만 얹는 이유, 되돌리는 조건 |
| [golden-dataset-brief.md](llmops/golden-dataset-brief.md) | 골든셋을 우리가 안 쓰고 codex에 맡길 때 주는 의뢰서 |

## decisions — 왜 그렇게 정했나

되돌리는 조건이 각 문서 안에 있다. `scope`는 `service`(제품 코드)와 `harness`(작업 방식)로 갈린다.

| 날짜 | 결정 | scope | status |
|---|---|---|---|
| 2026-07-22 | [분석은 in-process 큐 + LangGraph fan-out으로 돌린다](decisions/2026-07-22-analysis-execution-engine.md) | service | active |
| 2026-07-22 | [하네스를 버전 폴더로 나눈다](decisions/2026-07-22-harness-layout.md) | harness | active |
| 2026-07-22 | [관측은 Langfuse로 한다](decisions/2026-07-22-observability-tool.md) | service | superseded |
| 2026-07-22 | [이른 하네스를 걷어낸다](decisions/2026-07-22-strip-premature-harness.md) | harness | active |
| 2026-07-23 | [임베딩을 MVP에 넣는다](decisions/2026-07-23-embedding-in-mvp.md) | service | active |
| 2026-07-23 | [리뷰·아티팩트 skill은 실험으로 둔다](decisions/2026-07-23-experimental-review-artifact-skills.md) | harness | active |
| 2026-07-25 | [전문가 agent 명단](decisions/2026-07-25-specialist-roster.md) | harness | active |
| 2026-07-26 | [운영 배포 구성](decisions/2026-07-26-prod-deployment.md) | service | superseded |
| 2026-07-28 | [checkpoint 커넥션 안정화](decisions/2026-07-28-checkpoint-connection-stability.md) | service | active |
| 2026-07-31 | [분석 동시 실행에 상한을 두지 않는다](decisions/2026-07-31-no-analysis-concurrency-cap.md) | service | active |
| 2026-08-03 | [OpenAI 모델은 Responses API로 부르되 서버에 상태를 안 남긴다](decisions/2026-08-03-responses-api-without-server-state.md) | service | active |
| 2026-08-06 | [오케스트레이터는 도구를 한 번에 여러 개 부른다](decisions/2026-08-06-parallel-direct-tool-calls.md) | service | active |
| 2026-08-08 | [섹션 타임아웃은 실패 경계이고 성능 목표가 아니다](decisions/2026-08-08-section-timeout-is-a-failure-boundary.md) | service | active |
| 2026-08-19 | [하네스는 구현부터만 갖고, 러너 대신 skill 이 순서를 갖는다](decisions/2026-08-19-harness-v005-implementation-only.md) | harness | active |
| 2026-09-06 | [Codex도 같은 하네스를 쓰고 상대 CLI가 리뷰한다](decisions/2026-09-06-codex-harness-cross-review.md) | harness | active |
| 2026-09-10 | [안건은 틀이고, 실시간은 시작 선언만 잡으며, 주제는 요약이 낸다](decisions/2026-09-10-agenda-is-user-set-topics-are-summary-output.md) | service | active |
| 2026-09-28 | [실시간 lane 은 스트림으로 깨어나고, 시도는 로그이며, 마감은 호출에만 건다](decisions/2026-09-28-live-stream-consumption.md) | service | superseded |
| 2026-09-29 | [실시간 배치 게이트는 300 토큰 / 20 초다](decisions/2026-09-29-live-batch-gate-without-relations.md) | service | active |
| 2026-09-29 | [실시간 lane 은 폴링으로 읽고, 대기 칸의 재처리도 같은 폴링이 든다](decisions/2026-09-29-live-polling-reprocess.md) | service | active |
| 2026-09-29 | [분석 실행의 겹침은 advisory lock 이 아니라 한 번 적는 실행 임대가 막는다](decisions/2026-09-29-analysis-run-lease.md) | service | superseded |
| 2026-09-30 | [실시간 lane 의 회의 겹침은 회의당 열린 시도 하나로 막는다](decisions/2026-09-30-live-open-attempt-guard.md) | service | active |
| 2026-10-01 | [호출이 여럿인 흐름은 LangGraph 그래프로 짠다](decisions/2026-10-01-dag-flows-use-langgraph.md) | service | active |
| 2026-10-01 | [채팅 오케스트레이터는 지도만 보고 탐색 agent 에 맡긴다](decisions/2026-10-01-chat-delegates-to-explorers.md) | service | active |
| 2026-10-01 | [실시간 관계 원장은 heymoa-ai DB 의 작업 원장이고, 최종 관계는 회의 뒤 분석 본문으로 간다](decisions/2026-10-01-relation-ledger-in-ai-db.md) | service | superseded |
| 2026-10-03 | [DB 는 동기 엔진 하나와 관문 하나, 저장소는 어노테이션 주입](decisions/2026-10-03-sync-db-gateway.md) | service | active |
| 2026-10-05 | [분석 실행 임대는 짧게 쥐고 실행하는 프로세스가 DB 시계로 갱신한다](decisions/2026-10-05-analysis-run-lease-renewal.md) | service | active |
| 2026-10-06 | [실시간 관계 원장은 서버 하나다](decisions/2026-10-06-relation-ledger-on-server.md) | service | active |
| 2026-11-16 | [수명은 단계 목록이, 조립은 lane 과 등록기가 갖는다](decisions/2026-11-16-lifetime-by-stages.md) | service | active |
| 2026-11-16 | [`#` 주석은 쓰지 않고 docstring 만 쓴다](decisions/2026-11-16-no-inline-comments.md) | harness | active |
| 2026-11-20 | [채팅 지시문 c1(관계 종류 일곱 개 한정)은 효과가 재현되지 않았지만 둔다](decisions/2026-11-20-chat-relation-kinds-kept-unreproduced.md) | service | active |

첫 번째는 결정 넷 중 셋(in-process 큐·fan-out 그래프·`CachedPrompt`)이 APP-298에서 뒤집히거나
사라졌다. 결정 3(OpenAI)이 살아 있어서 문서 전체를 `superseded`로 두지 않고 본문에 표시했다.

## archive — 안 고치는 것

| 문서 | 무엇 |
|---|---|
| [2026-07-22-repo-knowledge-structure.md](archive/2026-07-22-repo-knowledge-structure.md) | 레포 지식 구조와 하네스 버전 관리를 정한 경위 |
| [ontology/](archive/ontology/README.md) | heymoa-ontology `4e2f86a` 의 실험 보고서와 확정 수치·규정. 발화 본문은 옮기지 않았다 |

## 여기 없는 것

| 무엇 | 어디 | 왜 여기 없나 |
|---|---|---|
| API·SSE 계약 원본 | `team-minswon/docs`의 `origin/main` | 복사하면 갈라진다. 읽기 전에 `git -C ../docs fetch origin`을 먼저 한다 |
| 작업 방식 규칙과 skill | [`harness/current/`](../harness/current/README.md) | 문서가 아니라 실행되는 규칙이다 |
| 각 레이어에 무엇을 넣나 | [`writing-code.md`](../harness/current/rules/writing-code.md) | 판정 흐름도가 원본이고 `architecture.md`가 링크한다 |
| 명령어와 레포 규칙 다섯 | [`CLAUDE.md`](../CLAUDE.md) | 항상 읽히는 자리라 짧게 유지한다 |
