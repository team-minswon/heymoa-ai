# 회의 뒤 분석 RELATIONS 지연 단축 — 구현 순서

- 이슈: [APP-847](https://linear.app/minswon/issue/APP-847)
- spec: docs `origin/docs/app-847/relations-latency:projects/PRO-48-명제-관계-온톨로지-재정립/spec/APP-847/spec.md` @ `dd6ad67`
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
| `src/heymoa/infrastructure/persistence/search/project_knowledge_index.py` | `_MEASURE`가 쌍마다 벡터를 변환하고 35만 행을 돌려준다 | `_MEASURE` 하나가 질의 벡터를 CTE에서 한 번만 변환하고 `WHERE surface >= :surface OR (semantic >= :semantic AND semantic <> 'NaN')`로 거른다. `measure_axes`는 문턱 0(`_EVERY_PAIR`)으로, `measure_eligible`은 받은 문턱으로 같은 SQL을 부른다. 잰 쌍 수는 `_COUNT_ITEMS` × 질의 수 |
| `src/heymoa/application/interfaces/project_knowledge_index.py` | `measure_axes(project_id, queries)` 하나 | `measure_axes`는 그대로(채팅). `measure_eligible(project_id, queries, floor) -> EligibleAxes`를 더하고, 값 객체 `AxisFloor`·`EligibleAxes`를 `KnowledgeAxes` 옆에 둔다 |
| `src/heymoa/infrastructure/observability/project_knowledge_index.py` | `MeasuredProjectKnowledgeIndex`가 `measure_axes`를 감싼다 | `measure_eligible`도 같은 방식으로 감싼다(연산 라벨 `measure_eligible`) |
| `src/heymoa/application/services/project_candidates.py` | `measure_axes` 뒤 `_eligible_of`로 거른다 | 정책 문턱으로 만든 `AxisFloor`를 `measure_eligible`에 넘기고 `_eligible_of`를 지운다. 보고의 `measured`는 `EligibleAxes.pairs`. 순위(`_candidates_of`)는 그대로 |
| `tests/…` | 위 호출자의 대역 | 대역에 `measure_eligible`을 더하고, 통합 테스트에 축 값 유지·문턱 동치·경계·`NaN`을 더한다 |

임베딩 재사용·병렬 그래프·단계 로그가 건드렸을 파일은 위 「범위를 줄인 것」에 따라 이 PR에서 바꾸지 않는다.

## 테스트

모델도 운영 DB도 부르지 않는다(유료 호출 $0).

| # | 막는 것 | 크기 | 종류·자리 | 판정 |
|---|---|---|---|---|
| T1 | 벡터 변환을 옮기다 축 값이 바뀌는 것(채팅 보호) | 항목 3 × 질의 1 | 통합 `tests/integration/test_project_knowledge_index.py` | `measure_axes` 값이 SQL `similarity`·알려진 코사인과 같다. 임베딩 없는 항목은 `None` |
| T2 | SQL 문턱이 Python 문턱과 달라지는 것 | 같음 | 같은 파일 | `measure_eligible` = `measure_axes`를 같은 규칙으로 거른 결과. 표면 문턱을 한 항목의 값과 정확히 같게 둔 경계, 임베딩 없음, 의미 점수만 넘음 |

범위를 줄이며 T3~T7(임베딩 재사용, 병렬, 실패 격리, 단계 로그, 실제 조립)은 대상이 없어져 뺐다. 시간은 테스트로 단언하지 않고 스크래치 스크립트로 재 `docs/measure.md`에 남긴다.

## 순서

```mermaid
flowchart LR
    S1[1 측정<br/>기준선·시간 목표] --> S2[2 벡터 변환 한 번]
    S2 --> S3[3 회의 전용 측정·SQL 문턱]
    S3 --> G[마지막 관문]
```

임베딩 재사용·병렬 그래프·단계 로그는 위 「범위를 줄인 것」에 따라 이 plan의 단계가 아니다.

### 1. 지금 점수 쿼리의 측정

- 바꾸는 것: 제품 코드는 바꾸지 않는다. 로컬 Postgres(pgvector·pg_trgm)에 운영 규모(명제 430 · 항목 815, 1536차원 벡터, 한글 문장)의 합성 데이터를 시드 고정으로 넣는 스크래치 스크립트로, 지금 `_MEASURE`의 `EXPLAIN (ANALYZE, BUFFERS)`, `measure_axes` 전체 시간, Python 문턱·순위 시간을 잰다. 같은 시드로 명제별 후보 집합을 뽑아 둔다.
- 남기는 것: `docs/measure.md`(측정 조건, DB / 전송 / Python 내역, 시간 목표의 근거). 스크립트는 커밋하지 않는다.
- 검증: 세 구간의 합이 전체 시간과 맞는지 본다.
- 되돌리기: 문서 커밋 하나다.

### 2. 질의 벡터를 한 번만 변환

- 바꾸는 것: `_MEASURE`에서 질의 쪽을 CTE 물리화(`WITH … AS MATERIALIZED`)로 한 번만 `vector`로 바꾼다. 채팅 `measure_axes`와 회의 경로가 같은 SQL을 쓴다.
- 검증: T1. `TEST_DATABASE_URL=<로컬 DB> uv run pytest tests/integration/test_project_knowledge_index.py -m "integration and not eval"`.
- 되돌리기: 이 커밋만 revert하면 된다.

### 3. 회의 전용 측정과 SQL 문턱

- 바꾸는 것: port에 `AxisFloor`·`EligibleAxes`와 `measure_eligible`을 더한다. `_MEASURE`에 `WHERE surface >= :surface OR (semantic >= :semantic AND semantic <> 'NaN')`를 두고, `measure_axes`는 문턱 0(`_EVERY_PAIR`)으로, `measure_eligible`은 받은 문턱으로 부른다. 감싸개가 새 메서드를 감싸고, `ProjectCandidates`가 `measure_eligible`을 불러 `_eligible_of`를 지운다. 보고의 `measured`는 `EligibleAxes.pairs`.
- 검증: T2와 경계·`NaN` 테스트, `tests/unit/application/meeting_analysis/test_project_candidates.py`. 1단계 스크립트로 명제별 후보 집합이 1단계와 같은지 맞대고 시간을 `measure.md`에 적는다.
- 되돌리기: 이 커밋만 revert하면 된다. 채팅 경로는 같은 SQL을 문턱 0으로 부르므로 결과가 그대로다.

## 마지막 관문

3단계 뒤 PR을 열기 전에 한 번에 돈다.

- `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`
- `uv run ruff format --check .`
- `TEST_DATABASE_URL=<로컬 DB> uv run pytest -m "integration and not eval"` (통합 테스트는 공유 DB라 `-n` 없이)
- `uv run pytest -m "pair and not eval"` — `heymoa-app:local` 이미지가 없으면 건너뛰지 않고 실패로 본다
- 1단계 스크립트의 마지막 측정. 같은 합성 데이터에서 `measure_eligible`을 거친 후보 모으기 합계가 **6초 이하**(1단계 기준 51.1초, 고친 쿼리 실측 약 5.2초에 여유를 둔 값)이고, 명제별 후보 집합이 1단계와 같아야 한다([measure.md](docs/measure.md))
- 운영 배포 뒤 확인(관문이 아니라 관측): 비슷한 규모 회의의 `프로젝트 대비 도착 항목 모음 elapsed_ms`가 **20초 이하**. 측정의 운영 배수(약 2.1배)로 옮긴 예상치는 약 11초이고, 배수를 가를 수 없어 여유를 두었다

PR을 쓰는 레포라 CI도 돌지만, 짝 검사와 1단계 측정은 CI에 없다. 여기서 돌리지 않으면 아무 데서도 돌지 않는다.

## 안 하는 것

- 인덱스(GIN·HNSW)와 질의마다 상위 k개 자르기. spec의 `## 범위 밖`과 `## 검토한 다른 안`에 이유가 있다.
- 앞 52초의 원인 수정. 6단계 로그가 운영에서 정체를 보여 준 뒤에 정한다.
- RELATIONS·EVALUATION·기존 SUMMARY 영역 전체를 그래프로 옮기는 전환(ADR 2026-10-01의 "아직 아님" 줄). 이 이슈는 RELATIONS 안의 갈래만 그래프로 묶는다.
- `measure.md`를 만든 측정 스크립트를 벤치마크나 테스트로 남기는 일. 한 번 재는 도구라 커밋하지 않는다.
