# 노트 안건 확정 모듈과 두 그래프 도입 — 순서

- 이슈: [APP-1054](https://linear.app/minswon/issue/APP-1054)
- spec: docs `docs/app-1054/live-agenda-settle:projects/PRO-36-프로젝트-맥락-연결/spec/APP-1054/spec.md` @ `dafdf08`
- 프로젝트 브랜치: `pro-36/회의-간-연결` ← `dev`
- APP 브랜치: `feat/app-1054/live-agenda-settle` ← `pro-36/회의-간-연결`
- 병합: APP → PRO 는 squash(`merge-worktree.sh`), PRO → dev 는 rebase. 검증 넷과 짝 검사(server ① 이미지) 통과 뒤
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | ai 계약(`openapi3-ai.yml`)의 SUMMARY sections 모양과 「명제는 정확히 한 섹션」이 바뀐다 — 계약 파일은 마감 때 docs 로 고친다. 요청의 `inputs.agendas` 는 server ② 전까지 오므로 `presentation/schemas/meeting_input.py` 가 `extra="forbid"` 라 칸을 지우지 않고 받아서 버린다. 서버 쪽 새 경로는 `test_server_contract.py` 의 `CALLED_PATHS` 에 더한다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 확정 규칙의 값(주기 8·문턱 60·대표 3·재시도 3·medium)은 `exp/live-agenda @ 13fc9bcb` 실행 기록(journal)의 채택값이다. 「소속 없는 명제 상한」과 「1개짜리 안건 치우기」는 실험 코드에 규칙이 없어 넣지 않는다(있는 것은 0개 안건 삭제뿐) |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블 | 실시간 `AGENDA` 출력은 dev 에서 이미 빠져 있다(`agent/live/model_io/output.py` `_KINDS`). 남은 것은 안건 창 규칙·drop 사유·정책 칸·BELONGS_TO 후보다. `ProposalKind.AGENDA` 와 서버 입력 Literal 은 옛 원장을 읽으므로 남긴다. 채팅 안건 쓰기 도구 셋은 dev(APP-929)에 있다. 마이그레이션은 0029 한 장이고 새 표 둘만 더한다(안건 색인 `agenda_index`, 노트당 한 행인 확정 진행 `agenda_settle_progress` — 담당·만료·마지막 확정 sequence). 기존 `live_context_progress` 는 건드리지 않는다(사용자 결정) |
| 되돌리기 | 복구 비용 | 0029 는 더하기만이라 downgrade 로 지운다. 일꾼은 조립에서 빼면 멈춘다. 회의 뒤 확정은 그래프 첫 노드 교체라 커밋 revert 로 돌아간다. 다만 ai 는 server ① 보다 먼저 배포하면 안 된다(옛 server 가 새 sections 칸을 거절) |
| 사람에게 물은 것 | 열린 질문 | 되돌리는 문턱은 운영 계측 뒤로(spec). 「출발점 없이 확정할 때도 `planned` 안건 제목을 넣는다」와 「회의 뒤 확정은 실험대로 전사 전체」는 추천안을 기본으로 진행한다고 사용자에게 알렸다 |

## 구조 — 하나의 확정 모듈, 두 그래프

```mermaid
flowchart LR
    subgraph 모듈["안건 확정 모듈 (표준)"]
      R[입력 조립<br/>새로·증분] --> C[확정 호출<br/>빈 답 재시도] --> A[결과 풀기<br/>맞대기·따라가기·planned 보호]
    end
    L[회의 중 확정 그래프<br/>담당 잡기 → GET → 확정 → PUT → 색인] --> 모듈
    P[회의 뒤 요약 그래프<br/>첫 노드 = 회의 뒤 확정] --> 모듈
```

- 확정 모듈은 LangGraph 하위 그래프 하나다(`infrastructure/agent/agendas/settle_graph.py`). 입력 조립·결과 풀기는 application 의 순수 함수, 모델 호출은 노드다. 회의 중 일꾼과 회의 뒤 요약 그래프가 같은 하위 그래프를 부른다.
- 회의 중 확정 일꾼도 LangGraph 그래프다(`live_settle_graph.py`): 읽기 → 확정 하위 그래프 → 쓰기 → 색인. 폴링·담당 잡기는 지금 관계 일꾼과 같은 서비스·일꾼 모양을 따른다.

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `src/heymoa/application/dto/agendas.py` | (신규) | `AgendaDto`(id 또는 ref·제목·완료·planned·명제 id들)·`NoteAgendasDto`(asOfSequence·안건들). 불변식: 명제는 최대 한 안건 |
| `src/heymoa/application/services/agendas/` | (신규) | `inputs.py`(새로·증분 입력 조립, 대표 고르기), `resolve.py`(번호 → 안건, `align`·`follow`, 0개 안건 삭제와 planned 보호), `live_settle_service.py`(폴링·담당 잡기·묶음 세기) |
| `src/heymoa/application/interfaces/agendas.py` | (신규) | port 셋: `NoteAgendas`(load·save), `AgendaSettler`(확정 호출), `AgendaIndex`(제목 임베딩 넣기·지우기·찾기) |
| `src/heymoa/application/policies/agendas.py` · `infrastructure/policies/agendas.yml` | (신규) | 확정 정책: 주기·새로 확정 문턱·대표 수·재시도·모델 사양(회의 중·회의 뒤) |
| `src/heymoa/infrastructure/agent/agendas/` | (신규) | `model_io.py`(렌더·출력 스키마), `settle_graph.py`(확정 하위 그래프), `live_settle_graph.py` |
| `src/heymoa/infrastructure/policies/prompts.yml` | `meeting/agenda-segmentation` | `agenda/settle` 추가(실험 `settle.md` 윤문판), 경계 프롬프트 삭제 |
| `src/heymoa/infrastructure/server/agendas.py` · `schemas/agendas.py` | (신규) | `HttpNoteAgendas`: `GET/PUT /internal/v1/notes/{noteId}/agendas`. 409 는 회의 종료 오류로 옮긴다 |
| `src/heymoa/infrastructure/persistence/search/records/agenda.py` · `agenda_index_dao.py` · `migrations/versions/0029_agenda_index.py` | (신규) | 안건 색인 테이블(`agenda_index`) + 확정 진행 표(`agenda_settle_progress`) — 새 표 둘, 기존 표 변경 없음 |
| `src/heymoa/infrastructure/workers/live_agendas.py` · `container/live_lanes.py` · `container/__init__.py` | 관계 일꾼만 | 세 번째 일꾼 `live-agendas` 조립 |
| `src/heymoa/application/services/live_dispatch/cycle.py` | 배치 뒤 관계 신호 | 같은 자리에서 확정 신호 |
| `src/heymoa/infrastructure/agent/analysis/agenda_graph.py` · `agenda.py` · `meeting.py` | 경계 노드(`_segment_node`)·`ReadingOutput.title` | 첫 노드가 확정 하위 그래프(회의 뒤 모드, 전사 포함). 요약은 제목을 쓰지 않는다 |
| `src/heymoa/application/services/meeting_analysis/agenda/agendas.py` | 연속 구간 `build_agendas` | 소속으로 묶는 처리 단위(비연속·소속 없음 허용) |
| `src/heymoa/application/dto/meeting_analysis/summary.py` | 비지 않은 members·ordinal·결정 ⊆ 안건 명제 | 안건 id 또는 ref·완료·asOfSequence, 빈 소속 허용, 결정은 「이 노트의 명제」 |
| `src/heymoa/infrastructure/server/schemas/meeting_results.py` · `meeting_result_archive.py` | `_SummarySectionBody{ordinal,…}` | `agendaId`·`ref`·`completed`·`proposalIds`, 결과 최상위 `asOfSequence` |
| `src/heymoa/application/services/live/derive_changes.py` · `domain/value_objects/change.py` · `application/policies/classification.py` · `policies/live.yml` · `agent/live/classifier.py` | 안건 창 규칙 | 삭제 |
| `src/heymoa/application/services/relations/live.py` · `candidates.py` · `stage.py` · `policies/relations.yml` · `domain/value_objects/meeting_relation.py` | BELONGS_TO 후보 | 삭제 |
| `src/heymoa/infrastructure/tools/heymoa/{writes,args,befores,names,cards,reads,__init__}.py` | 안건 쓰기 도구 셋·사전 안건 읽기 | 쓰기 셋 삭제, 읽기는 안건 GET 모양으로 |
| `src/heymoa/infrastructure/tools/` · `container/adapters.py` | 명제 검색만 | 안건 검색 도구(`AgendaIndex` 읽기) |

## 순서

### 1. 안건 확정 모듈의 순수 함수
- 바꾸는 것: `dto/agendas.py`, `services/agendas/inputs.py`·`resolve.py`(실험 `settle._render` 의 입력 규칙, `lean._incremental`·`_follow`, `score.align` 을 옮김), `planned` 보호
- 검증: `uv run pytest tests/unit/application/agendas -q`
- 되돌리기: 신규 파일뿐이라 revert 로 끝

### 2. 확정 하위 그래프와 정책·지시문
- 바꾸는 것: `agent/agendas/model_io.py`·`settle_graph.py`, `agendas.yml`·정책 로딩, `prompts.yml` 의 `agenda/settle`, 빈 답 재시도
- 검증: `uv run pytest tests/unit/infrastructure/agent/agendas -q` (대역 모델로 빈 답 재시도·번호 풀기)
- 되돌리기: 신규 + 정책 칸 추가라 revert

### 3. 서버 안건 클라이언트
- 바꾸는 것: `server/agendas.py`·`schemas/agendas.py`, `CALLED_PATHS`
- 검증: `uv run pytest tests/unit/infrastructure/server -q` (MockTransport, 409·401·재시도)
- 되돌리기: revert

### 4. 안건 색인 테이블과 확정 진행 표
- 바꾸는 것: 0029 마이그레이션(새 표 둘: 안건 색인 + 확정 진행), record·DAO(색인 채우기·확정 대기 회의 찾기·담당 잡기). 채팅 안건 검색 도구는 채팅 도구 묶음·지시문을 함께 건드려 7단계 뒤 9단계로 옮긴다
- 검증: `uv run pytest tests/integration/test_migrations.py tests/unit/infrastructure/tools -q`
- 되돌리기: downgrade 0028 + revert

### 5. 회의 중 확정 일꾼
- 바꾸는 것: `live_settle_service.py`, `live_settle_graph.py`, `workers/live_agendas.py`, 조립, `cycle.py` 신호
- 검증: `uv run pytest tests/unit/application/live tests/unit/infrastructure/container -q`
- 되돌리기: 조립에서 빼면 멈춘다. revert

### 6. 회의 뒤 확정과 sections 새 모양
- 바꾸는 것: `agenda_graph.py` 첫 노드, 처리 단위 묶기, `ReadingOutput.title` 삭제, summary DTO·callback 스키마, `inputs.agendas` 받고 버리기
- 검증: `uv run pytest tests/unit/application/meeting_analysis tests/unit/infrastructure/agent/meeting_analysis tests/unit/infrastructure/server -q`
- 되돌리기: revert(이 단계부터 server ① 이 먼저 나가야 한다)

### 7. 옛 안건 경로 삭제
- 바꾸는 것: 안건 창 규칙, BELONGS_TO 후보·정의, 채팅 안건 쓰기 도구 셋, 경계 프롬프트
- 검증: `uv run pytest -q`(단위 전체)
- 되돌리기: revert

### 8. tester·재측정·짝 검사
- 지시문 재측정: 운영 지시문(`agenda/settle`)과 운영 렌더(`render_settle`)는 실험과 세 곳이 다르다 — 앞서 정한 번호를 그대로 쓰라는 문장(사람이 적은 안건 잇기), 「끝난 회의」·이탈·관계 정의 줄 삭제, 회의 중 입력의 화자 이름 없음. 실험 회의 셋(짧은 12 + 긴 7)을 운영 지시문·렌더로 다시 돌려 B-cubed 를 실험 채택 구성과 맞댄다(구독 모델). 떨어지면 지시문을 실험 쪽으로 되돌린다
- 프롬프트 절차: Codex sol 독립 리뷰 → 한국어 윤문 뒤 확정
- tester 가 실패 경로를 더한다(빈 답 3번 실패 시 직전 유지, 회의 종료 409, 0개 planned 안건 유지, 재분석 시 id 유지, 합치기·쪼개기 id).
- server ① 브랜치 이미지로 `uv run pytest -m "pair and not eval"` 를 돌린다. 이미지가 없으면 판정 못 함으로 둔다.

### 9. 채팅 안건 검색 도구
- 바꾸는 것: `AgendaReader` 포트·DAO 읽기, `agendas_search` 도구와 도구 묶음 등록
- 검증: `uv run pytest tests/unit/infrastructure/tools -q`
- 되돌리기: revert

## 마지막 관문

7 단계 뒤와 tester 뒤에 `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest` 를 한 번씩. 짝 검사는 server ① 이미지가 나온 뒤 PR 전에 한 번.

## 안 하는 것

- 확정 품질 개선(긴 운영 회의 약 80%, 빈 답 줄이기, 회의 뒤 확정을 요약만으로): 성능 개선 단계
- `ProposalKind.AGENDA` 와 서버 입력 Literal 삭제: server ② 뒤
- 회의 간 연결: APP-827
