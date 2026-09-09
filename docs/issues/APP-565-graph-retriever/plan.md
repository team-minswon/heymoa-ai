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
- 대조 결과(2026-09-10, docs `spec/APP-568/spec.md @ d035cd5`): 요청은 `itemId` 반복·`hops`·`limit`·`direction`(revision 없음), 응답은 `relations`(각 `hop`)·`items`·`truncated`·`truncatedAtHop`, 근거 없음, **이어 읽기 커서 없음**. 어댑터는 `hops=1` 로 한 번 읽고 `truncated` 를 그대로 올린다. 코어가 frontier 를 조각으로 읽다 잘리면 반으로 갈라 다시 읽되 읽기마다 조회 예산에 센다(Codex 6회차 P2 — 어댑터가 나누면 예산 우회). 항목 하나가 잘리면 받은 만큼 싣고 RELATION_LIMIT 부분 결과, 그 항목은 unread(상세 조회의 관계 커서로 읽는 길은 후속). 거절은 인자 → 승인 버전 → 존재 순 400·409·404(spec @ 6dbb23f, `BAD_REQUEST` → INVALID_REQUEST). 어댑터는 순서를 모르고 코드만 옮긴다. 생성 계약 `openapi3-server.yml @ 4e8e35f`(docs `docs/pro-34/specs`) 의 200 예시 원문을 `relations-contract-example.json` 으로 두고 응답 모양을 대조했다 — 키·타입 전부 일치. 첫 미러(1add545)의 예시는 끝점 항목이 빠져 있어 서버가 고쳤다. pair 는 서버 브랜치가 PRO 에 합쳐진 뒤

### 4b. 도구 연결과 기본값 정리 — 4a 뒤

- 바꾸는 것: `infrastructure/tools/knowledge_graph.py`(탐색 도구 하나), 렌더, `tools/catalog.py`·`tools/__init__.py`·container. 도구 출력에 종료 사유와 읽지 못한 frontier 를 싣는다. 같은 파일을 만지는 김에 기존 도구의 페이지 기본값 셋을 정책으로 빼고 DTO 의 죽은 `KnowledgePage()` 기본값을 지운다
- 검증: 도구 단위 + `tests/integration/test_chat_tools_loop.py` 회귀
- 되돌리기: 도구 등록만 빼면 기존 목록·상세 도구로 돌아간다

### 4c. 승인 항목 색인 사전 적재 — 4b 뒤

- 왜: 선택 프로젝트의 승인 사실은 질문과 무관하게 늘 필요한 근거라 모델이 목록 도구를 부를지 고를 일이 아니다. 노트 목록처럼 코드가 싣는다(사용자 결정 — 크기·구조로 정해지는 것은 코드가 싣고 뜻으로 정해지는 것만 모델이 고른다)
- 바꾸는 것: `context/retrievers/scoped.py` 가 `ProjectKnowledge` 를 받아 `turn.project_ids` 마다 현재 승인 항목 첫 페이지를 읽고, `rendering/project_knowledge.index` 로 `id@revision`·kind·content 한 줄씩 싣는다. 페이지 크기는 `RenderingLimits.knowledge_index_items`(신규). 읽기 실패는 빈 목록으로 숨기지 않고 실패 문장으로 싣는다. `builder.py` 가 `ToolDeps.knowledge` 를 리트리버에 넘긴다
- 검증: 리트리버 단위(가짜 `ProjectKnowledge`), 기존 `test_retrievers.py` 회귀
- 되돌리기: 리트리버 인자 하나. 모델은 목록 도구로 돌아간다
- 깊이 1 이웃 사전 읽기는 **하지 않는다** — 상세 도구 응답이 직접 관계를 이미 싣는다. spec 의 「AI 가 시작 항목·깊이·방향을 정한다」 는 그대로다

### 4d. 서술 문장 길이를 코드로 — 4c 와 독립

- 왜: 화면 단계 줄에 그대로 서는 문장의 길이를 프롬프트의 "40자" 로만 지키고 있었다. 결정적으로 자를 수 있는 값이다
- 바꾸는 것: `stream/events.py` `_flush_narration` 이 `RenderingLimits.narration_chars`(신규, 40) 로 자른다. 세 프롬프트(`chat/scoped`·`providers/linear`·`providers/github`)에서 글자 수를 빼고 "한 문장" 만 남긴다. `test_예고_문장에_길이_한도가_있다` 는 자르는 코드를 본다
- 검증: 스트림 단위, 정책 테스트
- 되돌리기: revert

### 4e. `chat/scoped` 재작성과 도구 docstring — 4c 뒤

- 왜: 프롬프트 절반이 코드가 이미 강제하는 것(범위 먼저·워크스페이스 밖·선택 프로젝트)의 되풀이와 근거 문장이고, `@[제목](noteId:…)` 표기 문단은 web·server 어디도 안 보내는 죽은 규칙이다
- 바꾸는 것: 프롬프트에는 모델만 정할 수 있는 것만 남긴다 — 말투, 근거 없으면 없다고, 넓혀 찾았으면 어느 회의인지 밝히기(`test_scope_prompt_semantics.py` 가 요구하는 "열어도 됩니다"·"어느 회의" 유지), 승인 사실은 색인에 있고 관계·근거·배경은 지식 도구로 읽는다는 한 줄. current=false·stale·페이지 이어 읽기·depth 기준은 각 도구 docstring 으로 옮긴다. 표기 문단과 근거 문장은 지운다
- 검증: `test_scope_prompt_semantics.py`, 도구 스키마 테스트. **eval 은 이 PR 에서 안 돌린다** — 프롬프트 효과는 판정 못 함으로 남긴다
- 되돌리기: revert

### 4f. 분석 셋 — 형식 규칙을 후처리로

- 왜: "목록 기호·제목 금지" 는 결정적이다. "전사에 없는 번호" 와 "1~3개" 는 `_resolve_references` 와 스키마 maxItems 가 이미 처리한다
- 바꾸는 것: `agent/analysis/section.py` 가 항목 본문 앞의 목록 기호·제목 표시를 벗긴다. 세 프롬프트에서 그 규칙과 번호 규칙을 빼고 판단(어느 줄이 근거인가, 비울지, 명사형)만 남긴다. **셋은 바이트 단위로 같아야 한다**(캐시 프리픽스)
- 검증: 섹션 단위, 프롬프트 동일성 테스트
- 되돌리기: revert

### 4g. `live/context` — 생성 시점에 스키마가 제약하는 줄만 삭제

- 왜: 검증기가 **거부** 하는 규칙(CLOSE 의 content 비움, RETRACTS, 한 후보 한 번)은 모델이 알아야 델타가 안 버려지므로 남긴다. 스키마가 **생성을 제약** 하는 것(항목 수 maxItems, 번호 범위, kind·role enum)만 되풀이다
- 바꾸는 것: "최대 7개" 와 번호 범위 문장을 뺀다. 회의·프로젝트 넷은 되풀이가 거부형 규칙뿐이라 손대지 않는다
- 검증: 재구성 eval 셋은 안 돌린다 — 판정 못 함
- 되돌리기: revert

### 4h. 범위 회의록의 짧은 전사는 코드가 싣는다 — eval 실패 9건의 원인

- 왜: 챗봇 eval 의 `note` profile 9건이 기준선에서도 실패했다. 요약이 없는 끝난 회의를 범위에 붙이면 리트리버가 "요약은 통째로, 전사는 검색으로" 라 전사 다섯 줄을 하나도 안 싣고 "진행 중이라 요약이 없다" 는 틀린 문장만 실었다. 모델이 `notes.read` 로 확인하려 하면 하네스의 워크스페이스 목록이 비어 경계 밖으로 걸렸다. 무엇을 실을지를 크기로 정할 수 있는 자리를 모델에 맡긴 결과다
- 바꾸는 것: `rendering/notes.scoped` 가 전사가 `RenderingLimits.scoped_transcript_chars`(신규) 안이면 통째로 싣고 넘으면 "안 실었다, 검색으로" 를 블록에 적는다. 요약 없음 문장을 상태별로 가른다(`SUMMARY_PENDING`). 리트리버는 범위 id 를 도구와 같은 선(`allows`)으로 거른다. 프롬프트의 "범위 회의록은 요약만 실려 있다" 줄은 코드가 블록에 적으므로 뺀다. eval 하네스는 `note` profile 의 회의록을 워크스페이스 목록에도 싣는다(실제 서비스와 같게)
- 검증: 렌더·리트리버 단위, 챗봇 eval `note-*` 9건 재실행
- 되돌리기: revert

### 4i. 챗봇 보정 리트리버 — 가져온 근거가 부족하면 코드가 먼저 넓힌다 (CRAG)

- 왜: "검색을 부를지" 를 모델이 정하던 자리가 eval 에서 흔들렸다. 질문의 낱말이 실린 블록에 얼마나 겹치는지는 코드가 결정적으로 잴 수 있고, 부족하면 도구가 쓰는 것과 같은 검색 경로(범위 먼저 → 워크스페이스)를 미리 돌려 hit 를 뒤에 붙이면 왕복 하나가 준다(사용자 결정)
- 바꾸는 것: `context/retrievers/corrective.py`(`Scoped` 위에 판정과 사전 검색), `ContextKind.CORRECTIVE`, 정책 `ContextCorrection`(겹침 문턱·미리 읽을 hit 수)을 `TurnLimits` 에, `profiles.yml` 의 `context: corrective`. 검색 경로 `_scope_first` 는 도구와 리트리버가 같이 쓰므로 `application/services/scoped_search.py` 로 올린다. 리트리버는 `ToolDeps` 를 받는다
- 검증: 리트리버 단위(겹침 충분·부족·검색 실패), 도구 회귀, 챗봇 eval 전체
- 되돌리기: `profiles.yml` 을 `context: scoped` 로

### 4j. 최종 분석의 근거 보정 — 낸 항목의 근거가 그 줄을 받치는지 코드가 대조

- 왜: eval 규칙 `evidence_supports_item` 이 하는 대조(낱말 겹침·완료 주장·담당자)를 운영 코드는 안 한다. 근거가 안 받치는 항목은 지금 조용히 나간다
- 바꾸는 것: `agent/analysis/section.py` 가 항목마다 근거 줄과 본문의 겹침을 보고, 안 받치는 근거는 떼고 센다(`unsupported`). 섹션의 절반 넘게 떨어지면 그 섹션만 한 번 다시 묻는다(정책 `retry` 안에서)
- 검증: 섹션 단위, 분석 eval 전체
- 되돌리기: revert

### 4k. 번호표와 매퍼 — 모델은 번호만 옮기고 코드가 id 로 되돌린다

- 왜: 채팅만 TSID 를 프롬프트에 그대로 실어 모델이 13자를 옮겨 적었고, 한 글자를 틀리면 서버 404 로 한 왕복 뒤에야 드러났다. 실시간·분석은 이미 번호로 답하는데 그 `enumerate(…, 1)`·`items[number-1]` 이 다섯 자리에 따로 있었다(사용자 결정: 매퍼 모듈화)
- 바꾸는 것: `application/identifiers/ordinals.py` 의 `OrdinalTable`(번호 매기기·되돌리기·접두사·관대한 파싱) 하나로 실시간 `ModelInput`, 회의·프로젝트 분석 DTO 의 `*_numbers`, 전사·원장 렌더를 옮긴다. 채팅은 대화 단위 `ChatReferences`(N 회의록·P 프로젝트·K 승인 항목·R 관계·E 근거)를 `AgentContext` 가 들고 checkpoint state 로 이어 받으며(리뷰 1회차 P2 — 턴마다 다시 매기면 이력의 번호가 다른 회의록을 가리킴), 렌더가 번호를 매기며 도구 다섯이 번호를 받아 id·revision·approval_version 을 표에서 꺼낸다. 표 밖 번호는 서버에 묻지 않고 `UNKNOWN_*` 로 끝난다. 도구 카드 target 은 표로 id 를 되돌린다
- 검증: `OrdinalTable` 단위, 렌더·도구·리트리버·스트림 단위, 통합(채팅 셋), 챗봇 eval 전체
- 되돌리기: revert. 도구 인자 이름(`note`·`project`·`item`·`start`)이 바뀌므로 Langfuse 운영 프롬프트가 옛 이름을 적고 있으면 같이 되돌린다

### 4l. 프롬프트 슬롯 조립기 — 근거 자리는 프롬프트가 정한다

- 왜: 지시문 뒤에 근거 블록을 코드가 이어 붙여서 프롬프트 템플릿이 자리를 정할 수 없었다(사용자 결정: 템플릿 슬롯화, 캐시에 지장 없게)
- 바꾸는 것: `llm/template.py` `assemble` 이 `{{scope}}` 같은 슬롯에 섹션을 끼운다. 첫 슬롯 앞까지가 `Stable`, 그 뒤가 `PerRun` 이라 슬롯을 맨 뒤에 두면 캐시 접두사가 그대로다. 슬롯이 없으면 지시 뒤에 순서대로 붙어 예전과 바이트 단위로 같고, 안 부른 섹션도 뒤에 붙어 잃지 않는다. 리트리버는 `build_sections`(scope·projects·notes·knowledge·searched). 분석(transcript·ledger)·회의·프로젝트(input)·provider 도 같은 조립기를 지나되 슬롯은 아직 안 적는다
- 검증: 조립기 단위, 오케스트레이터 접두사 순서 단위, 챗봇 eval 전체
- 되돌리기: 프롬프트에서 슬롯 줄을 지우면 코드 변경 없이 예전 모양이다

### 5. 단계 보고와 관측 — 4l 뒤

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
    D2 --> D3[4c 색인 사전 적재]
    D3 --> D5[4e 프롬프트 재작성]
    D2 --> D4[4d 서술 길이]
    D5 --> D6[4f 분석 후처리]
    D6 --> D7[4g live 되풀이 삭제]
    D7 --> D8[4h 짧은 전사 통째 적재]
    D8 --> D9[4i 챗봇 보정 리트리버]
    D9 --> D10[4j 분석 근거 보정]
    D10 --> D11[4k 번호표·매퍼]
    D11 --> D12[4l 프롬프트 슬롯]
    D12 --> E[5 관측]
    C --> F[6 프로젝트 간 제안]
    S[APP-563 계약 checkpoint] -.->|원문 대조| D1
    S -.->|callback 이름 대조| F
```

## 마지막 관문

1~3단계가 끝나면 `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`를 한 번 통째로 돌린다(단위는 `-n auto` 가능, 통합은 직렬). 4~6단계는 같은 관문을 다시 돈다. 여러 파일·구조가 바뀌므로 Codex 전체 범위 교차 리뷰를 한 번 돈다. pair 와 서버 원문 대조는 APP-563 checkpoint 와 서버 이미지가 나온 뒤이고, 그 전까지 서버 계약 정합은 "판정 못 함"으로 둔다.

## 안 하는 것

항목 revision 이력 도구(서버 내부 지식 조회에 이력 계약이 없다 — APP-563 에 요청으로 남김), 깊이 1 이웃 사전 읽기(상세 도구가 이미 싣는다), 임시 SQL·LLM 생성 query, 새 벡터 저장소·그래프 DB, 사용자가 고르지 않은 프로젝트 자동 탐색, 서버의 일괄 읽기 구현과 제안 저장·승인(APP-563), 회의 제목·요약 영역(화면이 요구할 때 별도 이슈), 액션 아이템 판단 lane(보류, `parked/app-461/action-item-proposal`).
