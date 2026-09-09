# 승인 지식 Graph Retriever와 프로젝트 간 연결 제안 — 구현 순서

- 이슈: [APP-565](https://linear.app/minswon/issue/APP-565)
- spec: docs `origin/main:projects/PRO-34-회의-결과-확정과-프로젝트-연결/spec/APP-461/spec.md` @ `28c3604`
  — 「Agentic RAG의 그래프 읽기」·「그래프 정제와 프로젝트 간 연결」 절. APP-565 전용 spec은 쓰지 않고
  이 두 절을 근거로 쓴다(사용자 결정). 서버 계약은 [APP-563](https://linear.app/minswon/issue/APP-563)
- 프로젝트 브랜치: `pro-34/meeting-results-project-links` ← `dev`
- APP 브랜치: `feat/app-565/graph-retriever` ← `pro-34/meeting-results-project-links`
- 병합: APP → PRO는 squash, PRO → dev는 rebase(APP-460/462/464 소비자 연결 뒤)
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | AI 계약(`openapi3-ai.yml`)에는 읽기 도구가 없어 어긋날 것이 없다. 서버의 일괄 확장 조회와 제안 저장 계약은 아직 없고 APP-563이 낸다. 그전까지 4·5단계는 시작하지 않는다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 없다. 깊이·항목·관계·조회 횟수·본문·시간 예산은 합성 사례로 검증한 초기값이고 정책 파일에서 바꾼다. 서버 상세 조회가 전체 읽기 뒤 메모리 페이징이라는 사실은 APP-461 plan의 Graph Reader 조사(`/tmp/pro-34-app462-graph-retriever-research.md`, 서버 `ProjectKnowledge*Dao`)에서 확인했다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | 기존 `ProjectKnowledge` port(`application/interfaces/project_knowledge.py`)와 도구 셋(`infrastructure/tools/project_knowledge.py`)·관측(`observability/project_knowledge.py`)은 그대로 둔다. 새 port·서비스는 별개 파일이고 마이그레이션은 없다. 대역은 `tests/unit/application/knowledge_graph/`의 합성 Reader 하나 |
| 되돌리기 | 복구 비용은 얼마인가 | 1~3단계는 안쪽 값·서비스뿐이라 revert로 끝난다. 4단계 도구 노출을 빼면 기존 목록·상세 도구가 그대로 남는다. 저장하는 것이 없다 |
| 사람에게 물은 것 | spec의 열린 질문에 답이 났나 | "서버 일괄 Graph Reader의 페이지·근거 선택 계약"은 APP-563이 답한다. "프로젝트 간 연결의 승인 주체·다중 프로젝트 기준 보관"도 APP-563. 둘 다 이 plan의 1~3단계를 막지 않는다. 사용자는 APP-462가 병목이 아니면 병렬로 가기로 했다 |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `application/dto/knowledge_graph.py` | (신규) | 탐색 scope·승인 버전·시작 항목·방향·깊이 요청 값, frontier 확장 요청·응답 값, 결과 값(항목·원래 방향 관계 집합·부분 결과·종료 사유·조회 횟수·도달 깊이). 불변식은 만들 때 검사. frontier 페이지는 기본값 없이 정책이 준다. 조회 횟수·도달 깊이는 답변이 아니라 관측이 쓴다 |
| `application/dto/project_knowledge.py` | 한 번 읽기 계약 상한 `_MAX_PAGE_SIZE`, 운영 코드가 안 쓰는 `KnowledgePage()` 기본값 | 상한을 `MAX_PAGE_SIZE`로 공개해 정책이 대조한다(1단계). 죽은 기본값은 4단계에서 지운다 |
| `application/interfaces/knowledge_graph.py` | (신규) | frontier 항목 묶음의 직접 관계·양 끝점을 같은 승인 버전에서 읽는 port 하나. 근거 본문은 기존 `ProjectKnowledge.read_item` 재사용 |
| `application/policies/knowledge_graph.py` | (신규) | 깊이·항목·관계·조회 횟수·페이지·본문·시간 예산. 기본값 없이 필수. 페이지는 `MAX_PAGE_SIZE`를 기동에서 대조 |
| `application/services/knowledge_graph.py` | (신규) | `GraphRetriever`(I/O 와 루프)와 `_TraversalProgress`(다음에 무엇을 읽고 언제 멈추나). 방문 키 항목 ID/revision, 중복 키 관계 ID. 종료 사유 구분, 승인 버전 변경은 CONFLICT |
| `infrastructure/policies/knowledge-graph.yml` · `heymoa.yml` · `loading.py` · `infra/policies/pair.yml` | 기존 정책 조립 | 예산 정책 등록. 모델 호출 자리가 없으므로 `call_sites()`에는 안 든다 |
| `domain/value_objects/knowledge_graph.py` | (신규) | 탐색 방향과 종료 사유 enum. 종료 사유는 **어느 상한에 잘렸는지**까지 가른다(깊이·항목·관계·조회·시간). 부분 결과인지가 여기 붙는다. 실패·취소·버전 충돌은 사유가 아니라 오류(`KnowledgeReadError`·`CancelledError`)로 올린다 — 기존 어댑터가 `CONFLICT`를 이미 그렇게 약속했다 |
| `infrastructure/server/knowledge_graph.py` · `schemas/knowledge_graph.py` | (신규, 4단계) | APP-563 GET 소비 어댑터. 봉투·승인 버전·오류 코드 번역 |
| `infrastructure/tools/knowledge_graph.py` · `tools/catalog.py` · container | (신규/기존, 4단계) | 승인 목록에서 시작 항목을 고르는 기존 도구 위에 탐색 도구 하나. 도구 출력에 종료 사유와 읽지 못한 frontier를 싣는다 |
| `infrastructure/tools/project_knowledge.py` | 도구 인자 기본값 `limit = 50` 셋이 코드에 박힘 | 4단계에서 정책으로 뺀다 |
| `infrastructure/observability/knowledge_graph.py` | (신규, 5단계) | 단계 보고를 기존 observer 방식으로. 종료 사유를 라벨로 남겨 어느 상한에 잘렸는지가 지표에 보인다 |
| `infrastructure/observability/project_knowledge.py` | 기존 지식 조회 관측. 렌더가 잘라낸 것(`has_more`)은 모델에게만 보이고 지표에 없다 | 5단계에서 잘림 여부를 함께 기록한다 |
| `application/dto/project_analysis/job.py` 등 (6단계) | 목적 enum | 프로젝트 간 연결·정제 제안 목적. APP-563 저장 계약 뒤 |

## 순서

### 1. 탐색 값과 port, 예산 정책

- 바꾸는 것: `application/dto/knowledge_graph.py`, `interfaces/knowledge_graph.py`, `policies/knowledge_graph.py`, `domain/value_objects/knowledge_graph.py`. 요청·응답·결과 값의 불변식(같은 승인 버전, 방향 고정, 항목 revision 양수, 관계 끝점이 항목 집합 안), 예산 필수 필드
- 정한 것: 종료 사유는 상한별(`DEPTH_LIMIT`·`ITEM_LIMIT`·`RELATION_LIMIT`·`READ_LIMIT`·`TIME_LIMIT`)과 `NO_RELATIONS`·`COMPLETE`. 부분 결과일 때만 읽지 못한 frontier가 남는다. 실패·취소·버전 충돌은 오류. 페이지 크기는 정책 `page_limit`
- 검증: `uv run pytest tests/unit/application/knowledge_graph -m 'not eval' -q`, 변경 파일 mypy·ruff
- 되돌리기: 이 커밋만 revert. 호출자 없음

### 2. frontier 확장 서비스

- 바꾸는 것: `application/services/knowledge_graph.py`. 합성 Reader로 작업→결정→이슈, 순환·합류, 페이지와 승인 버전 변경, 외부 scope·옛 revision·같은 ID 다른 본문, 제한 종료·취소
- 정한 것: 요청 깊이가 정책 `max_depth`를 넘으면 거절하지 않고 상한까지 읽어 `DEPTH_LIMIT`으로 돌려준다(사용자 편의 우선 — 거절은 모델 재호출 왕복만큼 답을 늦춘다). 조정 사실은 도구 출력과 관측이 적는다. 상한마다 어느 것에 닿았는지를 종료 사유로 돌려준다. 상한은 읽기 직전에 보므로 한 페이지·한 조회 시간만큼은 넘을 수 있다. 시간 상한은 진행 중인 조회를 끊지 않는다(HTTP timeout 이 자른다)
- 검증: 위 단위 + `uv run lint-imports --cache-dir .cache/import-linter`
- 되돌리기: revert. 저장 없음

### 3. 정책 등록과 tester

- 바꾸는 것: `infrastructure/policies/knowledge-graph.yml`, `heymoa.yml`, `loading.py`, `infra/policies/pair.yml`, 정책 테스트 목록. tester가 실패 경로를 더한다
- 검증: `uv run pytest tests/unit/infrastructure/policies tests/unit/application/knowledge_graph -m 'not eval' -q`
- 되돌리기: revert

### 4a. 서버 어댑터와 스키마 — 가정 계약으로 먼저

- 바꾸는 것: `infrastructure/server/knowledge_graph.py`(APP-563 GET 소비 어댑터), `schemas/knowledge_graph.py`, 두 지식 어댑터가 같이 쓰는 GET·봉투·페이지 검증을 `server/knowledge_request.py`로 뺀다. 계약 문서가 아직 없으므로 코어가 APP-563 댓글에 적어 둔 가정으로 wire 를 정한다 — 경로는 기존 지식 조회 옆 `knowledge/relations`, 응답은 상세 조회의 관계 페이지와 같은 봉투에 `endpoints` 를 더한 모양. fixture 는 `tests/fixtures/knowledge_graph/`에 **손으로 쓴 표본**이고, 서버 export 원문으로 바꾸는 것은 checkpoint 뒤다(사용자 결정 — 서버를 기다리지 않고 tester 전까지 진행)
- 검증: 어댑터 단위. 기존 `test_project_knowledge.py` 회귀
- 되돌리기: revert. 호출자 없음
- checkpoint 뒤 할 일: 어댑터·스키마·fixture 를 계약 원문과 대조. 코어는 안 바뀐다

### 4b. 도구 연결과 기본값 정리 — 4a 뒤

- 바꾸는 것: `infrastructure/tools/knowledge_graph.py`(탐색 도구 하나), 렌더, `tools/catalog.py`·`tools/__init__.py`·container. 도구 출력에 종료 사유와 읽지 못한 frontier 를 싣는다. 같은 파일을 만지는 김에 기존 도구의 페이지 기본값 셋을 정책으로 빼고 DTO 의 죽은 `KnowledgePage()` 기본값을 지운다
- 검증: 도구 단위 + `tests/integration/test_chat_tools_loop.py` 회귀
- 되돌리기: 도구 등록만 빼면 기존 목록·상세 도구로 돌아간다

### 5. 단계 보고와 관측 — 4b 뒤

- 바꾸는 것: observer, tool_call_start/result 상관관계. 공개 retrieval 이벤트는 AsyncAPI 소비자 검토 뒤에만. 종료 사유를 지표 라벨로, 기존 지식 조회 observer에도 잘림 여부를 더한다
- 검증: observer 단위, 기존 관측 회귀

### 6. 프로젝트 간 연결·정제 제안 생성 — 생성은 먼저, callback 본문은 APP-563 저장 계약 뒤

- 바꾸는 것: 단일 목적 실행에 목적 하나, 입력 값(프로젝트별 승인본·승인 버전), 생성기·렌더·출력 스키마. callback 본문 어댑터는 4a 와 같은 가정 방식으로 쓰되 이름 대조는 checkpoint 뒤. 한 PR로 크면 `/moa:split`
- 검증: 합성 fixture 단위. 실제 PG + 서버 export 왕복은 checkpoint 뒤
- 되돌리기: 목적 등록만 빼면 기존 비교·요약이 그대로다

```mermaid
flowchart LR
    A[1 값·port·정책] --> B[2 frontier 확장 서비스]
    B --> C[3 정책 등록·tester]
    C --> D1[4a 서버 어댑터·스키마]
    D1 --> D2[4b 도구·container]
    D2 --> E[5 관측]
    C --> F[6 프로젝트 간 제안]
    S[APP-563 계약 checkpoint] -.->|원문 대조| D1
    S -.->|callback 이름 대조| F
```

## 마지막 관문

1~3단계가 끝나면 `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`를 한 번 통째로 돌린다(단위는 `-n auto` 가능, 통합은 직렬). 4~6단계는 같은 관문을 다시 돈다. 여러 파일·구조가 바뀌므로 Codex 전체 범위 교차 리뷰를 한 번 돈다. pair 와 서버 원문 대조는 APP-563 checkpoint 와 서버 이미지가 나온 뒤이고, 그 전까지 서버 계약 정합은 "판정 못 함"으로 둔다.

## 안 하는 것

임시 SQL·LLM 생성 query, 새 벡터 저장소·그래프 DB, 사용자가 고르지 않은 프로젝트 자동 탐색, 서버의 일괄 읽기 구현과 제안 저장·승인(APP-563), 회의 제목·요약 영역(화면이 요구할 때 별도 이슈), 액션 아이템 판단 lane(보류, `parked/app-461/action-item-proposal`).
