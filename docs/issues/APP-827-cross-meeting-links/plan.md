# 회의 간 연결 판정, 회의 뒤 요약 정리, 프로젝트 요약 교체 — 구현 순서

- 이슈: [APP-827](https://linear.app/minswon/issue/APP-827)
- spec: docs `docs/app-827/cross-meeting-links:projects/PRO-36-프로젝트-맥락-연결/spec/APP-827/spec.md` @ `e7b03d3` (계약 제안 `docs/openapi.yaml` 같은 폴더)
- 프로젝트 브랜치: `pro-36/회의-간-연결` ← `dev`
- APP 브랜치: `feat/app-827/cross-meeting-links` ← `pro-36/회의-간-연결`
- 병합: APP → PRO 는 squash(`merge-worktree.sh`, APP-1054·APP-925 가 PRO 에 들어간 뒤), PRO → dev 는 rebase
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

이 브랜치에는 계획보다 먼저 실험 레인 커밋 둘(`e65a2b2d`·`33c679eb`, `benchmarks/meeting_links/`)이 있다. 판정 구조·지시문의 출처이고 제품 코드는 아니다.

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | server `feat/app-925/agendas-and-meeting-links` @ `8e261682` 의 `priorNotes`·callback 받기·`meeting-links` 조회와 spec 계약 제안이 같다(server 세션과 칸 단위로 맞춤). ai 요청 스키마는 `extra="forbid"`(`presentation/schemas/base.py:33`)라 server 가 `priorNotes` 를 먼저 실으면 옛 ai 가 요청 전체를 거절한다 → server 는 `analysis.prior-notes` 기본 0(키 없음)으로 두고 ai 배포 뒤 30 으로 켠다(합의) |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 판정 수치는 `docs/reports/meeting_links/20261006T112944Z-cross-meeting-links/` (같은 기준 재채점). 약한 관계를 버린 뒤 호출 5.06 → 4.21 은 CDLM 3회차 기록에서 셌다(가설의 37%가 강한 관계). 부분 변경 정의의 효과는 `pc-1012` 실험 중 — 결과 전에는 지시문 문장만 넣고 수치를 주장하지 않는다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블 | 요청 DTO `MeetingInputDto`(`application/dto/meeting_analysis/input.py:155`) — `input_version` 이 `asdict(inputs)` 해시라(`persistence/runs/meeting_archive.py:99-128`) 빈 `prior_notes` 는 키를 뺀다(`:125-127` 선례). 결과 DTO `RelationResultDto`(`dto/meeting_analysis/result.py:34`)·wire `MeetingRelationsBody`(`server/schemas/meeting_results.py:94`)·보관본 `_relations()`(`server/schemas/meeting_result_archive.py:48`). 채팅 도구 `project_knowledge_summary` 와 summary 체인, 프로젝트 분석 lane 전용 파일(아래 6단계). 공유라서 남기는 것: `dto/project_analysis/input.py`, `services/project_analysis/project_candidate_service.py`·`project_index_sync_service.py`(회의 RELATIONS 후보), `persistence/runs/records.py` 의 `RunRecord`. 마이그레이션 없음 |
| 되돌리기 | 복구 비용 | 데이터를 바꾸는 단계가 없다(연결은 callback 본문에만, 테이블 drop 없음). 6단계 삭제는 revert 로 복구되고, server ① 이 생성을 먼저 멈춰 버려지는 요청이 없다 |
| 사람에게 물은 것 | spec 열린 질문 | 남은 하나(운영 큰 묶음에서 안건 이어짐 정밀·재현)는 실측 질문이라 구현 뒤 확인용 운영 회의 5개를 돌릴 때 함께 잰다. 그 밖의 결정(강한 관계 넷만·상태 안 바꿈·부분 변경 = 바꿈·검토 UI 없음·들어오는 연결 미표시·제안 카드 유지)은 10-12 사용자 결정으로 닫혔다 |

spec 과 코드가 어긋나는 곳이 하나 있다. spec 이 말하는 `RELATIONS_RETRY` 는 ai 에 이름이 없다 — server 가 RELATIONS 만 담은 새 요청을 보내면 ai 는 그 영역만 돈다(`presentation/schemas/meeting_analysis.py:32` `requested_regions`). 동작은 같아서 spec 을 고치지 않고 여기에만 적는다.

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `presentation/schemas/meeting_input.py` | `MeetingInputBody`(`:144`) | `priorNotes` 선택 칸과 하위 Body(노트·화자·안건·명제·근거) |
| `application/dto/meeting_analysis/input.py` | `MeetingInputDto` | `prior_notes: tuple[PriorNoteDto, ...]`(우리 말), 불변식은 만들 때 |
| `application/dto/meeting_analysis/meeting_links.py` | (신규) | `MeetingLink`·`AgendaLink`·`PriorNote` 값과 판정 결과 |
| `domain/value_objects/meeting_link.py` | (신규) | 관계 넷(바꿈·닫음)과 관계마다 필요한 조건, 결정 위 완료 → 승계(= 버림) 규칙 |
| `application/services/meeting_analysis/meeting_links/` | (신규) | 후보 고르기(표면 일치 순위) → 후보 단계 → 약한 가설 버림 → 검증 단계 → 조건 관문. 안건 이어짐(임베딩 상위 후보 → 한 호출) |
| `application/interfaces/meeting_analysis.py` | 분석 port 들 | `MeetingLinkJudge`(후보·검증·안건 이어짐 호출), `TextSimilarity`(제목 임베딩 유사도) port |
| `infrastructure/agent/analysis/meeting_links.py` | (신규) | 세 호출(후보·검증·안건 이어짐)의 렌더와 구조화 출력 — `agenda.py` 처럼 번호 규칙을 나눠 써서 한 파일 |
| `infrastructure/policies/meeting-analysis.yml`·`prompts.yml`·`loading.py` | 호출 자리·지시문 | 세 자리(`meeting_link_candidate`·`meeting_link_verify`·`agenda_link`, luna medium)와 지시문 키(`meeting/link-candidate`·`meeting/link-verify`·`meeting/agenda-link`) |
| `application/services/meeting_analysis/meeting_generation_service.py`·`agent/analysis/meeting_graph.py` | RELATIONS 는 SUMMARY 와 병렬, 서로 안 봄 | 명제 간 연결은 RELATIONS 안에서, 안건 이어짐은 회의 뒤 확정(APP-1054) 결과를 기다려서. RELATIONS 만 온 요청은 `GET /internal/v1/notes/{noteId}/agendas` 로 이번 안건을 읽음 |
| `dto/meeting_analysis/result.py`·`server/schemas/meeting_results.py`·`meeting_result_archive.py` | RELATIONS = projectRelations·taskChanges | `meetingLinks`·`agendaLinks` 추가, 옛 보관분은 빈 목록 |
| `infrastructure/tools/project_knowledge.py`·`server/project_knowledge.py`·`observability/project_knowledge.py` | `project_knowledge_summary` → `knowledge/concept-summary` | 그 도구와 summary 체인 삭제, `meeting-links` 내부 조회(`?noteId=`)를 읽는 도구 추가(같은 번들) |
| 프로젝트 분석 lane | 큐 일꾼·서비스·dto·정책·지시문·계측·실행 기록 DAO·설정 | 코드 삭제(목록은 6단계), 테이블은 남김 |

배치: 관계마다 필요한 조건과 결정 위 완료 규칙은 프레임워크 없이 참인 문장이라 `domain`. 후보 고르기·묶음 크기·호출 상한·약한 가설 버림은 정책이라 `application`. 임베딩은 지금 DAO 안에만 있어(`persistence/search/embeddings.py`) application port 를 새로 두고 기존 `Embeddings` 를 감싼 어댑터가 구현한다.

## 순서

```mermaid
flowchart LR
    S1[1 앞선 노트 받기] --> S4[4 명제 간 연결]
    S2[2 관계 규칙] --> S4
    S3[3 호출 자리·지시문] --> S4
    S3 --> S5[5 안건 이어짐]
    S4 --> S6[6 RELATIONS 에 싣기]
    S5 --> S6
    X[APP-1054 회의 뒤 확정<br/>PRO-36 합류] --> S6
    S6 --> S9[9 ai 계약]
    S7[7 채팅 도구 교체] --> S8[8 개념 요약 lane 삭제]
    X --> S10[10 회의 한 문장]
    S10 --> S11[11 안건 한 줄]
    S6 --> S12[12 제품 경로 재생 측정]
    S11 --> S12
```

1~5·7·8 은 APP-1054 를 기다리지 않는다. 6 만 회의 뒤 확정이 PRO-36 에 들어온 뒤다.

### 1. 분석 요청의 앞선 노트 받기
- 바꾸는 것: `MeetingInputBody` 에 `priorNotes`(선택), `MeetingInputDto.prior_notes`, 빈 값은 `input_version` 해시에서 뺌
- 검증: `uv run pytest -q tests/unit/presentation tests/unit/application/meeting_analysis -n 4`
- 되돌리기: 이 커밋만 revert. 이 단계만 먼저 배포돼도 server 가 켜기 전까지 동작은 같다

### 2. 관계 규칙(domain)과 판정 결과 값
- 바꾸는 것: `domain/value_objects/meeting_link.py`, `dto/meeting_analysis/meeting_links.py`
- 검증: 규칙 단위 테스트(조건 하나라도 「예」가 아니면 버림, 결정 위 완료는 내지 않음)
- 되돌리기: revert, 호출자 없음

### 3. 판정 호출 자리·지시문·출력 스키마
- 바꾸는 것: 세 호출 자리 정책(`meeting_links`), 지시문 셋(후보·검증은 채택 구성 그대로 — 부분 변경 문장은 실험에서 효과가 없어 판정 정의에만 둠, 안건 이어짐은 exp/live-agenda hierarchy2), `agent/analysis/meeting_links.py`(렌더·출력), 입력·초안 DTO, `test_output_schemas.py` 에 새 출력. 안건 이어짐은 측정 구성대로 **이번 안건마다 1호출**(병렬)이다
- 검증: `uv run pytest -q tests/unit/infrastructure/agent tests/unit/infrastructure/config -n 4`
- 되돌리기: revert, 아직 부르는 곳 없음

### 4. 명제 간 연결 서비스
- 바꾸는 것: `services/meeting_analysis/meeting_links/` 후보·검증 흐름, `MeetingLinkJudge` port 와 어댑터. 실패한 호출은 그 호출의 가설만 잃음
- 검증: 가짜 judge 로 단위 테스트(호출 상한·약한 가설 버림·끝점이 `priorNotes` 밖이면 보내기 전 거름·계측 값)
- 되돌리기: revert

### 5. 안건 이어짐 서비스
- 바꾸는 것: `TextSimilarity` port 와 `Embeddings` 감싼 어댑터, 이번 안건마다 앞선 안건 상위 후보 → 한 호출
- 검증: 가짜 유사도·가짜 judge 단위 테스트(앞선 노트에 안건이 없으면 빈 결과)
- 되돌리기: revert

### 6. RELATIONS 영역에 싣기 — 확정 공통 노드와 세 갈래 병렬 (APP-1054 가 들어온 뒤)
- 바꾸는 것: 회의 뒤 안건 확정(`agenda_graph.py` 맨 앞 `agendas` 노드)을 바깥 회의 그래프(`meeting_graph.py`)의 공통 맨 앞 노드로 올려 요약과 안건 이어짐이 한 결과를 쓴다(확정 한 번). RELATIONS 를 하위 그래프로 만들어 프로젝트 대비 ∥ 명제 간 연결(후보 병렬 → 검증 병렬) ∥ 안건 이어짐(확정 뒤)을 병렬로 돌리고 합친다. RELATIONS 만 온 요청(server `RELATIONS_RETRY`)은 확정 대신 저장된 안건 행을 읽는다. 결과 DTO·wire·보관본. 그래프는 단계마다 모든 노드를 기다리므로 영역 셋(요약·RELATIONS·담당)을 확정 뒤 한 단계에 두고, RELATIONS 의 세 갈래는 그 노드 안의 하위 그래프에서 돈다 — 명제 간 연결·프로젝트 대비도 확정(중앙 11초) 뒤에 출발한다. 영역끼리 간선을 이으면 요약이 연결을 기다린다
- 검증: `uv run pytest -q tests/unit/application/meeting_analysis tests/unit/infrastructure/server -n 4`, 이어서 짝 검사(서버를 `ANALYSIS_PRIOR_NOTES=30` 으로 띄움) `uv run pytest -m "pair and not eval"`
- 되돌리기: revert. server 가 prior-notes 를 끄면 연결 없이 예전처럼 돈다

### 7. 채팅 도구 교체
- 바꾸는 것: `project_knowledge_summary` 와 summary 체인(`dto/knowledge_summary.py`·`server/schemas/knowledge_summary.py`·`read_summary` 셋·`render_summary`) 삭제, `meeting-links` 내부 조회 도구 추가, 관련 테스트·픽스처·`prompts.yml` 탐색 지시문 언급. 내부 경로는 다른 에이전트 읽기와 같이 `requestedBy`·`turnId` 가 필수이고 멤버십을 검사하므로(server `8a2417a0`), 지식 조회(`knowledge_request.py`, 경로가 `knowledge/` 로 고정)가 아니라 에이전트 읽기 패턴(`infrastructure/tools/heymoa/reads.py` 의 `deps.heymoa.read(path, turn, ids)`)을 따른다
- 검증: `uv run pytest -q tests/unit/infrastructure/tools tests/unit/infrastructure/server tests/unit/infrastructure/agent/chatbot -n 4`
- 되돌리기: revert

### 8. 프로젝트 분석 lane 삭제
- 바꾸는 것: lane 전용 파일 — `application/services/project_analysis/{project_analysis_queue_service, project_execution_service, project_generation_service, references}.py`, `application/interfaces/project_analysis.py`, `application/policies/project_analysis.py`, `application/dto/project_analysis/{job, run, report, summary}.py`, `infrastructure/agent/analysis/project.py`·`outputs/project_summary.py`, `infrastructure/rendering/project.py`, `infrastructure/observability/project_analysis.py`, `persistence/runs/{project_analysis_run_dao, project_archive}.py`, `records.py` 의 `ProjectRunRecord`, `server/{project_requests, project_notifier}.py`, `server/schemas/{project_callback, project_result_archive}.py`, `presentation/schemas/project_analysis.py`, 조립(`container/analysis_lanes.py`·`container/__init__.py`·`main.py`), `policies/project-analysis.yml`·`heymoa.yml`·`loading.py`·`pair.yml` 항목, `prompts.yml` `project/concept-summary`, 설정 `PROJECT_CONSUMER_ENABLED`·`PROJECT_QUEUE_NAME` 과 배포 파일·짝 스택 큐, 전용 테스트와 벤치마크의 개념 요약 몫, 짝 검사 `tests/e2e/pair/test_meeting_analysis_lane.py` 의 개념 요약 두 건(server #453 이 생성을 멈춰 이미 실패한다 — 1054 짝 검사에서 확인). 공유 파일은 남긴다(위 경계)
- 검증: `uv run lint-imports --cache-dir .cache/import-linter && uv run pytest -q -n 4 tests/unit`
- 되돌리기: revert. 테이블은 그대로라 데이터 손실 없음

### 9. ai 계약 반영
- 바꾸는 것: docs `contracts/specs/openapi3-ai.yml` 에 callback `meetingLinks`·`agendaLinks`(spec 제안 그대로), 개념 요약 서술 삭제 — docs 브랜치에서 별도 커밋
- 검증: 문법 검사, `tests/unit/presentation/test_contract.py`
- 되돌리기: 문서 revert

### 10. 회의 한 문장 — 결정 종합을 해석 뒤로 (구현됨 b612a2cd)
- 구현에서 바뀐 것: 종합은 해석 뒤 **대조와 동시에** 돈다(차례 단계를 늘리지 않음). 실행 기한은 300초 그대로, 확정 예산만 60초. 아래 원래 문장 중 「기동 예산 검사에 종합 한 단계를 더함」은 하지 않았다
- 바꾸는 것: 회의 뒤 확정 예산 `agendas.yml` `final_budget_seconds` 110 → 60(실측 확정 1호출 p95 29초) 과 기동 예산 검사(`policies/loading.py`)에 종합 한 단계를 더함, `meeting-analysis.yml` `synthesize_with_reading` 을 끄고(종합이 해석 결과를 받음), `prompts.yml` `meeting/decision-synthesis` 의 headline 규칙을 「자리의 목적·성격과 중심 줄기 한 문장」으로. 문장은 측정한 지시문(`benchmarks/meeting_links/prompts/meeting-overview*.md` 중 채택판)의 회의 문장 규칙을 옮긴다
- 검증: `uv run pytest -q tests/unit/infrastructure/agent tests/unit/application/meeting_analysis -n 4`
- 되돌리기: revert, 칸 이름은 그대로라 server·web 영향 없음

### 11. 안건 한 줄 요약 (server 칸이 정해진 뒤 — server 가 모르는 callback 칸을 거절하므로 server 가 먼저)
- 구현에서 바뀐 것: 한 줄은 해석이 아니라 결정 종합 출력(`topic_lines`, 주제 번호 `T1`…)에 둔다. 측정한 OS2 가 회의 한 문장과 주제 한 줄을 한 호출에서 냈고, 10단계로 종합이 해석 결과를 받으므로 같은 구성이다. 주제 번호는 안건 순번으로 옮기고(`TopicOverviewDto.agenda`), 못 쓰는 줄은 그 줄만 버린다. wire 는 비면 칸을 뺀다(`exclude_if`)
- 바꾸는 것: `meeting/decision-synthesis` 출력에 주제 한 줄, 조립(`agenda_summary.py`)·wire(`meeting_results.py` SUMMARY sections)·보관본
- 검증: `test_output_schemas.py` 포함 단위, 짝 검사
- 되돌리기: revert. server 칸은 선택이라 비어도 된다

### 12. 제품 경로 재생 성능 측정
- 바꾸는 것: `benchmarks/meeting_links/replay.py` — 실험 묶음(운영·AMI)마다 앞선 회의로 `prior_notes` 를 채워 **제품** `analyze_meeting`(RELATIONS·SUMMARY)을 돌리고, 기존 판정자(연결 `MEETING_LINKS_JUDGE=v3`, 요약 `summary-judge`)와 호출 수·지연·토큰 계측으로 실험 기준선(CDLM 4회차, OS·AB2)과 맞댄다. 기준선·후보 각 3회차, 회의 단위 부호 검정
- 검증: 회의 한 묶음 smoke 뒤 전체
- 되돌리기: 벤치마크라 제품에 영향 없음

## 마지막 관문

6단계 짝 검사가 통과한 뒤, PRO-36 에 합치기 전에 `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest` 를 한 번 통째로 돌린다. PR 은 PRO-36 → dev 때 하나이므로 APP → PRO 는 이 관문이 전부다. 이어서 확인용 운영 회의 5개를 운영 경로로 한 번 돌려 spec 성공 기준(심은 강한 관계·충돌 90% 이상, 강한 관계 틀림, 안건 이어짐 정밀·재현)을 잰다.

## 안 하는 것

- 안건마다 해석이 끝나는 대로 대조하는 파이프라인 — 대조는 나뉜 안건에만 있어 이득이 호출 한 번 남짓이고 그래프가 크게 복잡해진다
- 프로젝트 대비와 회의 간 연결 판정 합치기 — 입력(승인 지식 대 앞선 노트)과 목적이 달라 품질 위험

- 강한 관계 틀림을 5% 아래로 내리는 개선 — 인터페이스 고정·병렬 개발 뒤 성능 개선으로
- 회의 뒤 요약 구조 변경(초록·종합 이동) — APP-1054
- SQS 큐·IAM 삭제 — 인프라 레포
- `project_analysis_runs` 등 테이블 drop — 보존 결정
