# 회의 뒤 분석 RELATIONS 지연 단축 — 구현 순서

- 이슈: [APP-847](https://linear.app/minswon/issue/APP-847)
- spec: docs `origin/docs/app-847/relations-latency:projects/PRO-48-명제-관계-온톨로지-재정립/spec/APP-847/spec.md` @ `6e8c3bf`
- 프로젝트 브랜치: 없음. 최근 PRO-48 이슈(APP-600·605·846)처럼 dev로 바로 올린다(사용자 결정)
- APP 브랜치: `perf/app-847/relations-latency` ← `dev`
- 병합: APP → `dev`, PR 하나를 squash로 병합한다. 검사 넷과 짝 검사, 피어 리뷰를 통과한 뒤에 병합한다
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## 범위를 줄인 것

측정·부하 결과(`docs/measure.md`)를 보고 사용자 지시(최소 구현)로 2·3단계만 한다. 점수 쿼리 수정만으로 동시 10개가 406초에서 32초, 루프 지연이 9초에서 1초 아래로 줄었다.

- 4단계(저장 임베딩 재사용): 아끼는 것이 명제 임베딩 약 5초와 비용 $0.0001 수준인데 port를 바꾼다. 뺀다.
- 5단계(갈래 병렬 그래프): 수정 뒤 후보 모으기가 수 초라 남는 이득이 10초 안팎인데 port·dto·테스트 8개 파일을 바꾼다. 뺀다.
- 6단계(단계 시간 로그): 다듬기 그래프의 노드 시간은 Langfuse trace(`refine-meeting-relations`)에 이미 남는다. 뺀다.
- 3단계의 port는 문자열 질의를 그대로 받는 `measure_eligible(project_id, queries, floor)`로 둔다(재사용을 빼서 명제 참조가 필요 없다). `measure_axes`와 같은 SQL을 문턱 0으로 부른다.
- 무거운 분석을 실시간 lane과 떼어 놓는 것은 코드가 아니라 배포로 한다(이미 있는 `ANALYSIS_CONSUMER_ENABLED`·`PROJECT_CONSUMER_ENABLED` 스위치로 별도 ECS 서비스). 이 PR의 범위가 아니다.
- 짝 검사 기동이 실패해도 컨테이너를 내리도록 `tests/e2e/pair/conftest.py`의 기동을 `try` 안으로 옮긴다(테스트 뒤 메모리가 남던 원인 하나).

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 어긋나지 않는다. 서버 계약(`openapi3-ai.yml`·`openapi3-server.yml`)의 요청·응답·callback을 건드리지 않는다. 바뀌는 port는 `ProjectKnowledgeIndex`(`application/interfaces/project_knowledge_index.py`)와 `MeetingGeneration`의 생성자로, 둘 다 레포 안쪽 경계다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 265초, 117초, `measured=350450 eligible=41182 candidates=2142 targets=507`, 임베딩 5.0초·1.6초, 그래프 탐색 0.8초는 운영 Loki 로그(run `0RT30P5QR34N8`)로 확인했다. 109초의 내역(벡터 변환이 원인이라는 것)은 추정이라, 1단계에서 잰다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | `measure_axes` 호출자는 `ProjectCandidates`와 채팅 도구 `infrastructure/tools/knowledge_graph.py` 둘이다(`proposal_index.py`·`benchmarks/index.py`·`tests/doubles/ports.py`의 같은 이름은 `ShortlistIndex`라 다른 port). 감싸개는 `MeasuredProjectKnowledgeIndex`(`observability/project_knowledge_index.py`). `MeetingGeneration(…)`·`from_policy` 호출자는 container `analysis_lanes.py`, `benchmarks/meeting/run.py`·`benchmarks/project/run.py`, 테스트 5개(`test_generation.py`·`test_evaluation_rubric.py`·`test_generation_boundary.py`·`test_meeting_execution.py`·`test_meeting_source_binding.py`). 마이그레이션은 없다 |
| 되돌리기 | 복구 비용은 얼마인가 | 쿼리·port·그래프·로그만 바뀌고 데이터를 쓰지 않는다. 단계마다 커밋을 revert하면 원상복구되고, 배포 뒤에는 이전 이미지를 다시 배포한다 |
| 사람에게 물은 것 | spec의 열린 질문에 답이 났나 | 명제 id 대응은 코드로 확인해 spec에 반영했다(둘 다 서버 `proposalId`). 시간 목표는 1단계 측정 뒤에 정해 이 plan과 이슈 본문에 적는다(사용자 결정). 앞 52초의 정체는 6단계 배포 뒤 운영 로그로 확인하며 이 plan의 관문이 아니다 |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `src/heymoa/infrastructure/persistence/search/project_knowledge_index.py` | `_MEASURE`가 쌍마다 벡터를 변환하고 35만 행을 돌려준다 | `_MEASURE`는 질의 벡터를 한 번만 변환한다. 회의 전용 `_MEASURE_ELIGIBLE`(문턱 `WHERE`)과 저장 임베딩 조회 `_STORED_EMBEDDINGS`(`candidate_index`의 id·revision·문장 일치)를 더한다 |
| `src/heymoa/application/interfaces/project_knowledge_index.py` | `measure_axes(project_id, queries: tuple[str, ...])` 하나 | `measure_axes`는 그대로 둔다(채팅). 회의 전용 `measure_proposals(project_id, proposals: tuple[MeetingProposal, ...], floor: AxisFloor)`를 더하고, 문턱 두 값의 값 객체 `AxisFloor`를 `KnowledgeAxes` 옆에 둔다 |
| `src/heymoa/infrastructure/observability/project_knowledge_index.py` | `MeasuredProjectKnowledgeIndex`가 `measure_axes`를 감싼다 | `measure_proposals`도 같은 방식으로 감싼다 |
| `src/heymoa/application/services/project_candidates.py` | `measure_axes` 뒤 `_eligible_of`로 거른다 | `measure_proposals`에 정책의 문턱을 넘기고 `_eligible_of`를 지운다. 순위(`_candidates_of`)는 그대로 |
| `src/heymoa/application/dto/meeting_analysis/relations_drafts.py` | (신규) | `RelationsDrafts`를 서비스 파일에서 옮겨 온다. port가 서비스를 import하지 않게 하려는 것이다 |
| `src/heymoa/application/interfaces/meeting_analysis.py` | `RelationRefiner`·`ProjectRelationTargets` 등 | `RelationsDraftsGenerator`(`generate_drafts(job) -> RelationsDrafts`) port를 더한다 |
| `src/heymoa/application/services/meeting_relations_generation.py` | `generate_relations_drafts`가 세 단계를 차례로 `await`한다 | 차례 실행 함수를 지운다. 갈래 둘(`generate_assignment_drafts`·`generate_project_drafts`, 선택 실패 격리 포함)을 공개해 그래프 노드가 부른다. 선별(`screen_relations_drafts`)은 그대로 |
| `src/heymoa/infrastructure/agent/analysis/relations_drafts_graph.py` | (신규) | `LangGraphRelationsDrafts`. START에서 다듬기·담당·후보 모으기→프로젝트 관계로 갈라 조립 노드에서 합친다. 노드는 application 함수와 port만 부른다 |
| `src/heymoa/application/services/meeting_generation.py` | `projects`·`refiner`·`assignment_window`를 받아 `generate_relations_drafts`를 부른다 | `relations: RelationsDraftsGenerator` 하나를 받아 부른다 |
| `src/heymoa/infrastructure/container/analysis_lanes.py` | 위 셋을 `from_policy`에 꽂는다 | `LangGraphRelationsDrafts(generator, refiner, projects, assignment_window)`를 만들어 꽂는다 |
| `src/heymoa/infrastructure/agent/analysis/relation_refinement_graph.py` | 노드 넷, 시간 기록 없음 | 노드 시간을 모아 끝에 관측 콜백으로 한 번 넘긴다 |
| `src/heymoa/infrastructure/observability/meeting_analysis.py` | 영역·안건·다듬기 결과 로그 | 다듬기 그래프와 RELATIONS 그래프의 단계 시간 로그를 한 줄씩 더한다 |
| `benchmarks/meeting/run.py`·`benchmarks/project/run.py` | `from_policy(projects=, refiner=)` | 제품과 같은 `LangGraphRelationsDrafts`를 꽂는다 |
| `tests/…` | 위 표의 호출자 | 아래 단계에서 함께 바꾼다. 선택 실패 격리 테스트(`test_generation.py`)는 그래프 테스트로 옮긴다 |

배치를 이렇게 정한 이유: 병렬은 LangGraph로 짜고 그래프는 `infrastructure/agent/`의 port 뒤에 둔다(ADR 2026-10-01). 그래서 순서를 정하던 application 함수는 사라지고, 갈래 하나하나와 선별 규칙만 application에 남는다.

## 테스트

T1~T6은 모델도 운영 DB도 부르지 않는다(유료 호출 $0). API 호출은 T7 한 번(약 $0.03)뿐이다. **관계 분석은 끝난 상태로 둔다.** 다듬기 port 자리에 원장 이어받기와 다듬은 관계가 든 `RefinedRelations`를 바로 돌려주는 대역(`test_generation.py`의 `Refiner`)을 꽂아, 다듬기 그래프와 모델 없이 나머지 갈래만 본다.

| # | 막는 것 | 크기 | 종류·자리 | 판정 |
|---|---|---|---|---|
| T1 | 벡터 변환을 옮기다 축 값이 바뀌는 것(채팅 보호) | 항목 4 × 질의 2 | 통합 `tests/integration/test_project_knowledge_index.py` | `measure_axes` 값이 Python으로 계산한 코사인·SQL `similarity`와 같다. 임베딩 없는 항목은 `None` |
| T2 | SQL 문턱이 Python 문턱과 달라지는 것 | 항목 6 × 명제 3 | 같은 파일 | `measure_proposals` = `measure_axes`를 문턱으로 거른 결과. 경계 사례: 문턱과 정확히 같은 값, 임베딩 없음, 의미 점수만 넘음 |
| T3 | 저장 임베딩을 잘못 쓰거나 안 쓰는 것 | 명제 4 | 같은 파일 | 저장본 맞음 / revision 다름 / 문장 다름 / 임베딩 빔 → 임베딩 대역 호출이 3개. 축 값은 모두 새로 산 경우와 같다 |
| T4 | 세 갈래가 사실은 차례로 도는 것 | 대역 셋 | 단위 `tests/unit/infrastructure/agent/meeting_analysis/` | 다듬기(완료 상태 대역)·담당·후보 모으기 대역이 셋 다 시작할 때까지 서로 기다리는 이벤트를 둔다. 차례로 돌면 첫 갈래가 못 끝나 시간 초과로 실패한다. 시간을 단언하지 않는다 |
| T5 | 선택 갈래 실패가 관계까지 날리는 것 | 대역 셋 | 같은 자리 | 담당 실패 → 관계·프로젝트 결과가 남는다. 후보 모으기 실패 → 관계·담당 결과가 남는다 |
| T6 | 단계 시간 로그 형식이 깨지는 것 | — | 단위 `tests/unit/infrastructure/observability/` | 두 줄의 형식과 단계 이름 |

### T7. 실제 조립 한 번 (API 최소)

인프라(로컬 Postgres·컨테이너)는 아끼지 않고, API는 대역으로 대신할 수 없는 자리만 부른다. T1~T6이 못 보는 것은 **실제 조립에서 세 갈래가 운영 규모로 함께 돌 때의 벽시계 시간**과 **바뀐 경로로 모델이 실제로 답하는가**다.

- 조립: 로컬 Postgres에 운영 규모(명제 430 · 항목 815)를 넣고, `candidate_index`에 명제 임베딩을 미리 채운다. `LangGraphRelationsDrafts`에 실제 `PgProjectKnowledgeIndex`와 실제 생성기를 꽂고, 다듬기는 관계 분석 완료 대역으로 둔다(다듬기 호출 56번을 부르지 않는다). 서버 읽기(승인 지식·그래프)는 로컬 대역이다.
- 부르는 API: 담당·기한 1번, 프로젝트 관계 1번(`openai/gpt-6-luna`), 항목 임베딩 815개 한 번(`text-embedding-3-small`). 명제 임베딩은 저장본을 쓰므로 0이어야 한다.
- 비용(`benchmarks/budget/pricing-snapshot-2026-10-01.yaml` 단가, 운영 run의 토큰 수 기준): 프로젝트 관계 입력 약 85k·담당 약 2k 토큰 ≈ $0.02, 출력 약 3k ≈ $0.003, 임베딩 약 25k ≈ $0.0005. **한 번에 약 $0.03.** 실행 전후 키 사용액을 적고, 다시 돌리지 않는다.
- 판정: 세 갈래의 시작 시각이 같고, RELATIONS 벽시계 시간이 가장 긴 갈래 + 여유 안이다. 명제 임베딩 구매 0. 담당·프로젝트 관계 초안이 선별을 통과한다(내용 품질은 이 이슈의 판정 대상이 아니다).
- 덤: 실제 임베딩이라 측정의 한계(난수 벡터라 문턱을 넘는 비율 3.9%, 운영 12%)도 이 데이터로 다시 잰다. `measure.md`에 적는다.
- 자리: 커밋하지 않는 스크래치 스크립트. 마지막 관문에서 한 번 돈다.

뺀 것: 시간을 단언하는 테스트(기기마다 흔들린다. 규모 측정은 스크래치 스크립트로 마지막 관문에서 한 번 돌리고 `measure.md`에 남긴다), 실제 다듬기 호출(관계 분석은 완료로 둔다. 56번 호출이 비용의 대부분이고 이 이슈가 바꾸지 않는다. 다듬기 그래프의 기존 테스트는 그대로), 새 짝 검사 케이스(기존 짝 검사를 마지막 관문에서 돌린다). `test_generation.py`의 선택 실패 테스트는 T5로 옮기고 원래 자리에서 지운다.

## 순서

```mermaid
flowchart LR
    S1[1 측정<br/>기준선·시간 목표] --> S2[2 벡터 변환 한 번]
    S2 --> S3[3 회의 전용 측정·SQL 문턱]
    S3 --> S4[4 저장 임베딩 재사용]
    S1 --> S5[5 갈래 병렬 그래프]
    S5 --> S6[6 단계 시간 로그]
    S4 --> G[마지막 관문]
    S6 --> G
```

2~4는 점수 쿼리 줄이고, 5~6은 RELATIONS 흐름 줄이다. 두 줄은 서로의 파일을 건드리지 않아 순서를 바꿔도 된다.

### 1. 지금 점수 쿼리의 측정

- 바꾸는 것: 제품 코드는 바꾸지 않는다. 로컬 Postgres(pgvector·pg_trgm, 통합 테스트 DB)에 운영 규모(명제 430개 이상, 프로젝트 항목 815개 이상, 1536차원 벡터, 한글 문장)의 합성 데이터를 시드 고정으로 넣는 일회성 스크립트를 스크래치에서 돌린다. 지금 `_MEASURE`에 `EXPLAIN (ANALYZE, BUFFERS)`, `measure_axes` 전체 시간, `_eligible_of`·`_candidates_of` 시간을 잰다. 같은 시드로 명제별 후보 집합을 뽑아 둔다(3단계에서 맞댄다).
- 남기는 것: `docs/issues/APP-847-relations-latency/docs/measure.md`에 측정 조건과 DB 계산 / 행 전송 / Python 처리 내역을 적는다. 이 결과로 **완료 기준의 시간 목표를 정해 이 plan의 `## 마지막 관문`과 이슈 본문에 적는다.** 스크립트는 커밋하지 않는다.
- 검증: `measure.md`에 세 구간의 합이 전체 시간과 맞는지 본다.
- 되돌리기: 문서 커밋 하나다.

### 2. `measure_axes`의 벡터 변환을 질의당 한 번으로

- 바꾸는 것: `_MEASURE`에서 질의 쪽을 CTE 물리화(`WITH … AS MATERIALIZED`)로 한 번만 `vector`로 바꾼다(1단계 측정에서 DB 47.9초 → 4.9초). 채팅 도구와 회의 경로가 함께 빨라진다.
- 검증: T1을 더하고 `TEST_POSTGRES_PORT=<로컬 포트> uv run pytest tests/integration/test_project_knowledge_index.py -m "integration and not eval"`. 1단계 스크립트로 시간을 다시 재 `measure.md`에 적는다.
- 되돌리기: 이 커밋만 revert하면 된다.

### 3. 회의 전용 측정과 SQL 문턱

- 바꾸는 것: port에 `AxisFloor`와 `measure_proposals`를 더하고, `PgProjectKnowledgeIndex`에 `_MEASURE_ELIGIBLE`을 구현한다. 감싸개 `MeasuredProjectKnowledgeIndex`가 새 메서드를 감싼다. `ProjectCandidates._collect_at_version`이 `measure_proposals`를 부르고 `_eligible_of`를 지운다. 이 단계의 임베딩은 지금처럼 모두 새로 산다(재사용은 4단계).
- 검증: `uv run pytest tests/unit/application/meeting_analysis/test_project_candidates.py -m "not eval and not integration and not e2e and not benchmark"` 와 T2를 더한 위 통합 테스트. 1단계 스크립트로 명제별 후보 집합이 1단계와 같은지 맞대고, 시간을 `measure.md`에 적는다.
- 되돌리기: 이 커밋만 revert하면 된다. port에 메서드를 더한 것이라 채팅 경로는 그대로다.

### 4. 저장된 명제 임베딩 재사용

- 바꾸는 것: `PgProjectKnowledgeIndex.measure_proposals`가 `_STORED_EMBEDDINGS`로 `candidate_index`에서 id·revision·문장이 모두 같고 임베딩이 있는 행을 읽고, 없는 명제만 `aembed_documents`로 산다.
- 검증: T3을 더한 위 통합 테스트.
- 되돌리기: 이 커밋만 revert하면 된다.

### 5. RELATIONS 갈래 병렬 그래프

- 바꾸는 것: `RelationsDrafts`를 dto로 옮기고 `RelationsDraftsGenerator` port를 더한다. `meeting_relations_generation.py`의 갈래 둘을 공개하고 차례 실행 함수를 지운다. `relations_drafts_graph.py`의 `LangGraphRelationsDrafts`를 만들고, `MeetingGeneration`·`from_policy`가 port 하나를 받게 바꾼다. container, 벤치마크 둘, 테스트 다섯을 함께 고친다.
- 검증: `uv run pytest tests/unit -m "not eval and not integration and not e2e and not benchmark"` 와 `uv run lint-imports --cache-dir .cache/import-linter`. T4·T5를 더하고, `test_generation.py`는 port 대역을 쓴다.
- 되돌리기: 이 커밋만 revert하면 된다. 커밋이 크므로 dto 이동과 port 추가를 앞 커밋으로 떼어도 된다.

### 6. 단계 시간 로그

- 바꾸는 것: 다듬기 그래프와 RELATIONS 그래프가 노드 시간을 모아 끝에서 관측 콜백을 한 번씩 부른다. `observability/meeting_analysis.py`가 그래프마다 회의 하나당 한 줄을 남긴다(`run_id`와 단계별 초). use case는 관측을 부르지 않는다.
- 검증: T6을 더하고, T4의 그래프 테스트에서 콜백이 회의마다 한 번 불리는지 본다.
- 되돌리기: 이 커밋만 revert하면 된다.

## 마지막 관문

6단계 뒤 PR을 열기 전에 한 번에 돈다.

- `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`
- `uv run ruff format --check .`
- `TEST_POSTGRES_PORT=<로컬 포트> uv run pytest -m "integration and not eval"` (통합 테스트는 공유 DB라 `-n` 없이)
- `uv run pytest -m "pair and not eval"` — `heymoa-app:local` 이미지가 없으면 건너뛰지 않고 실패로 본다
- 1단계 스크립트의 마지막 측정. 같은 합성 데이터에서 `measure_proposals` 합계가 **6초 이하**(1단계 기준 51.1초, 고친 쿼리 실측 약 5.2초에 여유를 둔 값)이고, 명제별 후보 집합이 1단계와 같아야 한다([measure.md](docs/measure.md))
- T7 실제 조립 한 번(약 $0.03, 실행 전후 키 사용액 기록)
- 운영 배포 뒤 확인(관문이 아니라 관측): 비슷한 규모 회의의 `프로젝트 대비 도착 항목 모음 elapsed_ms`가 **20초 이하**. 측정의 운영 배수(약 2.1배)로 옮긴 예상치는 약 11초이고, 배수를 가를 수 없어 여유를 두었다

PR을 쓰는 레포라 CI도 돌지만, 짝 검사와 1단계 측정은 CI에 없다. 여기서 돌리지 않으면 아무 데서도 돌지 않는다.

## 안 하는 것

- 인덱스(GIN·HNSW)와 질의마다 상위 k개 자르기. spec의 `## 범위 밖`과 `## 검토한 다른 안`에 이유가 있다.
- 앞 52초의 원인 수정. 6단계 로그가 운영에서 정체를 보여 준 뒤에 정한다.
- RELATIONS·EVALUATION·기존 SUMMARY 영역 전체를 그래프로 옮기는 전환(ADR 2026-10-01의 "아직 아님" 줄). 이 이슈는 RELATIONS 안의 갈래만 그래프로 묶는다.
- `measure.md`를 만든 측정 스크립트를 벤치마크나 테스트로 남기는 일. 한 번 재는 도구라 커밋하지 않는다.
