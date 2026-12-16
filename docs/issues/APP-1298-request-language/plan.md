# 요청 언어로 지시문·문구 고르기 구현 순서

- 이슈: [APP-1298](https://linear.app/minswon/issue/APP-1298)
- spec: docs `origin/docs/pro-66/specs:projects/PRO-66-웹-국제화/spec/APP-1298/spec.md` @ `0d2b2804` (마감 반영)
- 프로젝트 브랜치: `pro-66/웹-국제화` ← `dev`
- APP 브랜치: `feat/app-1298/request-language` ← `pro-66/웹-국제화`
- 병합: APP → `pro-66/웹-국제화`는 마지막 관문을 통과한 뒤 squash(PR 없이 `merge-worktree`). PRO → `dev`는 PRO-66을 마감할 때 rebase(PR)
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

짝 server 이슈는 [APP-1299](https://linear.app/minswon/issue/APP-1299)(docs `docs/app-1299/request-language` @ `7d876c1a`)다.
server가 언어를 보내기 시작하는 것은 APP-1299이고, 이 이슈는 그 전에 배포돼야 한다.

## 가두는 규칙

사용자 결정(10-26)이다. 변경이 한국어 경로로 번지지 않게 한다.

**기존 한국어 호출자와 테스트는 바꾸지 않는다. 한국어 테스트를 고쳐야 한다면 한국어 동작이 바뀐 것이므로 멈추고 알린다.**

그래서 모든 단계가 같은 모양을 따른다.

- **한국어 문구는 지금 있는 자리에 그대로 둔다.** 코드 상수, `profiles.yml`, `phrases/ko.yml` 모두 그대로다. 영어만 `phrases/en.yml`에 더한다. 이미 `tool_texts.py`가 도구 설명에 이렇게 하고 있다. 한국어는 선언 옆에 두고, 영어는 `chat/tool/…`로 갈아 끼운다.
- **새로 더하는 인자는 키워드이고 기본값이 지금의 한국어 동작이다.** 함수 시그니처는 위치 인자를 바꾸지 않는다.
- **새 DTO 필드는 기본값 `Language.KO`를 둔다.** `ChatTurn`과 `LiveSnapshotDto`만이 아니라 회의 요청·작업, 안건·관계 요청 DTO까지다.
- **한국어 정본 타입은 그대로다.** 분석 출력의 `Literal` 값이 그렇다. 영어는 경계에서만 바꾸고 되돌린다.

영어 전용 키의 접두는 둘이다. 기존 `chat/tool/`과 새 `code/`다. `code/` 아래 키는 코드에 한국어 기본값이 있는 문구의 영어판이다. 이 문구는 코드 쪽 목록 `code_texts()`가 키를 모은다(5단계).

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | docs `origin/main @ 5a4e7e5a`의 `openapi3-ai.yml`에서 세 요청 스키마가 모두 `additionalProperties: false`이고 `language`가 없다. 선택 필드를 더하는 것은 호환 변경이다. `ResolveToolApprovalRequest`는 코드에서 `AgentChatMessageRequest`를 상속하므로 수신 모델은 한 곳만 고치고, 계약은 두 스키마에 같은 필드를 적는다. `CreateMeetingAnalysisRequest`의 설명은 「결과를 바꾸지 않는 값은 inputs 밖에 두며 inputVersion에 들어가지 않는다」이다. `language`는 결과를 바꾸지만 요청 ID마다 server가 캡처 때 고정한다(APP-1299). 그래서 `language`는 `inputs` 밖 최상위에 두고 `input_version`(`persistence/runs/meeting_archive.py`)에 넣지 않는다. 기존 보관본의 digest가 그대로 남는다. 계약 설명 문장은 이 사실에 맞게 고친다. 대조 테스트 `tests/unit/presentation/test_contract.py`는 경로·operationId·응답·`min/max` 제약·`format`·스키마 이름의 포함 여부만 본다. 계약이 새 component를 만들면 그 이름을 우리 OpenAPI에서 찾으므로, 계약이 main에 들어가는 순간 `dev`의 같은 테스트가 실패한다. 그래서 계약은 enum을 **인라인**으로 적는다(2단계). snapshot 응답은 server 소유의 `openapi3-server.yml`이고, `test_server_contract.py`는 경로만 본다. `GET /internal/v1/prompts`의 이름 설명(「`prompts.yml`의 키」)은 목록에 `en:` 이름이 나오므로 같은 계약 PR에서 고친다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | spec에는 수치가 없다. spec이 적은 현재 상태는 코드로 확인했다. `container()`는 언어 없이 `load_policies`를 한 번 부른다. `DbPrompts`는 이름 하나로 지정 버전, DB 활성, yml 순서로 찾는다. `activate_prompts.py`는 한국어만 등록한다. `_load_prompts`는 언어 폴더가 없으면 `{}`를 돌려준다. `load_policies`로 세어 보니 지시문 키는 `ko` 33개, `en` 26개다. 차이 7개는 spec이 적은 `analysis.yml`의 5개와 `live/relate_inline`·`live/agenda_close`와 정확히 같다. 문구 키는 `ko` 125개, `en` 344개이고 차이는 모두 `en`에만 있는 `chat/tool/…`다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | **선택 지점.** 다섯 port에서 고른다. 채팅은 `AgentRunner`(`ChatTurn.language`), 회의 뒤 분석은 `MeetingRegionGeneration`(작업 DTO의 언어)이다. 실시간 분류는 `ContextClassifier`(`LiveSnapshotDto.language`)다. 실시간 연결은 `AgendaSettler`와 `RelationLinker`이고 각 요청 DTO의 언어로 고른다. 연결 워커의 `DueNoteDto`에는 언어가 없다. 그래도 안건과 관계 경로가 모두 `load_live_inputs` 안에서 `load_batch_snapshot`을 먼저 읽으므로 거기서 언어를 얻는다. 마이그레이션은 필요 없다. **승인 재개.** `ResolveToolApprovalRequest.to_turn`이 재개 요청의 언어로 `ChatTurn`을 만들어 같은 runner port를 부른다. 두 언어 runner는 각자 그래프를 컴파일하지만 노드 구성이 같다. 같은 checkpointer와 `thread_id`를 쓰며, server가 저장한 대화 언어를 재개에도 보내 같은 언어 그래프가 이어받는다. **조립 함수.** `build_chat_runner`·`build_live_context_classifier`·`LangChainMeetingGenerator`는 벤치마크, `tests/doubles/assembly.py`, eval이 한 언어 `Policies`로 직접 부른다. 이 시그니처는 바꾸지 않는다. **도구 카드.** `ToolCatalog.summarize_call`·`card_call`만 도구의 `summarize`·`describe`·`card`를 부른다. 이 둘이 그 언어의 문구를 문맥 변수에 담고 부르게 한다. 그러면 도구 함수 시그니처를 바꾸지 않아도 되고, 테스트가 함수를 직접 부를 때는 한국어 기본값이 나온다. `default_catalog`를 부르는 파일은 31개이고, `phrases`를 키워드 기본값으로 더하므로 그대로 둔다. **화면 문구의 계층.** application 상수(`_KINDS`·`plan.UNAVAILABLE`)는 infrastructure 정책을 import할 수 없다. 그래서 키워드 인자로 영어를 받고 기본값은 지금의 한국어 상수로 둔다. **실패 문구.** `ErrorEvent.of`는 `str(cause)`를 내보낸다. 그래서 spec 표의 세 파일 밖에서 올라온 `DomainError` 약 15곳의 한국어도 화면에 닿는다. 사용자 결정에 따라 영어 턴은 코드별 문구로 바꾼다(6단계). **분석 출력.** 구조화 출력의 스키마 생성(`meeting.py`의 `with_structured_output`)과 해석(`_parse`)은 모든 분석 출력이 지나는 경계 한 곳이다. 영어 라벨과 설명은 여기서만 바꾸고 되돌린다 |
| 되돌리기 | 복구 비용은 얼마인가 | ai DB 스키마 변경은 없다. 남는 데이터는 7단계 뒤 배포가 등록하는 `en:` 이름의 프롬프트 버전 행뿐이고 한국어 이름과 섞이지 않는다. 1~7단계는 커밋 revert로 원상복구된다. 8단계 전까지 운영은 한국어 한 벌로 조립된다. 한국어 문구와 기존 테스트를 건드리지 않으므로, 이 단계들의 한국어 동작은 기존 테스트가 그대로 지킨다. 운영 되돌리기는 spec 순서를 따른다. server(APP-1299)를 먼저 되돌리고, 큐에 `language`가 든 분석 요청이 남지 않았는지 확인한 뒤 ai를 되돌린다 |
| 사람에게 물은 것 | spec의 열린 질문에 답이 났나 | spec 열린 질문은 「없습니다」이다. 사용자가 정한 셋을 반영했다. 첫째, `wording.py`의 번호→이름 바꾸기는 두 언어에서 하고 내부 용어 세기는 한국어에서만 한다. 둘째, 승인 재개는 재개 요청의 언어를 쓴다. 셋째, ai를 되돌리기 전에 큐 잔여분을 확인하고 호환 코드는 두지 않는다. plan을 검토하며 사용자가 10-26에 정한 것은 아래와 같다. (가) 분석 출력 라벨은 한국어 `Literal`을 정본 타입으로 유지한다. 영어 지시문은 영어 라벨을 요구하고, 해석 경계에서 언어별 대응표로 한국어 정본 값으로 되돌린다. 파서와 그 테스트는 그대로다. (나) 영어 턴의 실패는 `code_of` 코드별 `code/chat/failure/<코드>` 영어 문구로 바꾸고, 한국어 턴은 지금처럼 예외 문구를 그대로 쓴다. (다) 위 「가두는 규칙」. (다)에 따라 한국어 문구는 지금 자리에 남고 영어만 `en.yml`에 둔다. spec도 이 결정으로 고쳤다(`38f6e98e`) |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `src/heymoa/presentation/schemas/chat.py` | `AgentChatMessageRequest`(`extra="forbid"`)를 재개 요청이 상속한다 | 선택 필드 `language`(기본 `ko`). `to_turn`이 넘긴다 |
| `src/heymoa/presentation/schemas/meeting_analysis.py` | `to_request`가 요청 DTO를 만든다 | 선택 필드 `language`, DTO로 넘긴다 |
| `src/heymoa/presentation/api/v1/agent_chat_router.py` | `admit(events, turn_id=, chat_id=)` | `language=` 키워드를 더한다 |
| `src/heymoa/presentation/schemas/events.py` | `ErrorEvent.of`가 `str(cause) or FAILED` | `event.message`가 있으면 그것을 앞에 둔다(한 줄). `FAILED`는 그대로 둔다 |
| `src/heymoa/main.py` | `TurnRunService`를 만든다 | 영어 실패 문구를 키워드로 넘긴다 |
| `src/heymoa/domain/entities/chat.py` | `ChatTurn` | `language: Language = Language.KO` |
| `src/heymoa/application/dto/meeting_analysis/job.py` · `dto/live/snapshot.py` · `dto/agendas.py` · `dto/relations.py` | 언어가 없다 | 회의 요청·작업, `LiveSnapshotDto`, `SettleRequestDto`, `RelateRequestDto`에 `language`(기본 `KO`) |
| `src/heymoa/application/dto/turn_events.py` | `TurnFailed(cause)` | 선택 필드 `message: str \| None = None`. 실패 코드는 원인 예외의 종류로 정해지므로, 종류를 지킨 채 화면 문구만 바꾸려면 이 칸이 필요하다 |
| `src/heymoa/application/services/agendas/live_inputs.py` · `services/agendas/inputs.py` · `services/agendas/live_settlement.py` · `services/live_link/relation_link.py` | `load_live_proposals`가 snapshot을 읽고 명제만 돌려준다 | 언어와 명제를 함께 돌려주는 함수를 더한다. `load_live_proposals`는 그 함수의 명제만 돌려주는 래퍼로 남긴다. 두 서비스는 새 함수를 쓰고 요청 DTO에 언어를 싣는다. 입력 빌더는 유지하고 호출부에서 `replace(request, language=…)`로 언어를 싣는다 |
| `src/heymoa/application/services/chat/turn_run_service.py` · `application/policies/failures.py` | 실패 문구가 모듈 상수이고 `code_of`가 코드를 고른다 | `admit`·`start`가 `language=`(기본 `KO`)를 받는다. 생성자가 영어 문구표를 키워드(기본 빈 표)로 받는다. `failures.py`에 「영어면 코드별 문구, 한국어면 `None`」을 고르는 함수 하나를 더한다 |
| `src/heymoa/application/services/chat/chat_references.py` · `services/chat/plan.py` | `_KINDS` 상수, `UNAVAILABLE` 상수 | `screen_name(label, kinds=_KINDS)`, `settle(…, unavailable=UNAVAILABLE)` |
| `src/heymoa/infrastructure/server/schemas/live.py` · `server/live_mapping.py` | `SnapshotBody`에 언어가 없다 | 선택 필드, `to_snapshot`이 넘긴다 |
| `src/heymoa/infrastructure/agent/chatbot/session.py` | `_report_failure`가 `TurnFailed(exc)` | 영어 runner면 `TurnFailed(exc, message=영어)`. 한국어는 그대로 |
| `src/heymoa/infrastructure/agent/chatbot/runner.py` · `stream/events.py` · `stream/wording.py` · `stream/tool_cards.py` | `default_catalog(rendering)`, `ProgressMoments(policy.progress)`, 번호→이름이 `_KINDS`를 쓰고 내부 용어를 늘 센다 | `default_catalog(rendering, phrases=policies.phrases)`. 영어 runner가 `kinds`를 넘기고 내부 용어 세기를 끈다. `TOOL_FAILED`·`{n}건` 형식은 `code/` 문구 |
| `src/heymoa/infrastructure/tools/__init__.py` · `tools/catalog.py` · `tools/card_texts.py`(신규) | 카탈로그가 문구를 모르고, 도구 함수가 한국어 문자열을 직접 낸다 | 카탈로그가 `phrases`를 받는다(기본 빈 묶음 = 한국어). `summarize_call`·`card_call`이 문맥 변수에 문구를 담고 부른다. `card_texts.py`는 `card_text(key, 한국어)`를 둔다. 영어 문구가 있으면 그것을, 없으면 한국어를 돌려준다. 키 목록은 `code_texts()`에 모은다 |
| `src/heymoa/infrastructure/tools/{agendas,transcripts,github,web,notes,plan,proposals}.py` · `tools/linear/*.py` · `tools/heymoa/cards.py` | `summarize`·`describe`·`card`·`title_of`가 한국어 리터럴을 낸다 | **시그니처는 그대로다.** 본문의 리터럴만 `card_text("code/chat/card/…", "한국어")`로 감싼다. `catalog.TRUNCATED`와 `transcripts.py`의 결과 머리도 같다 |
| `src/heymoa/infrastructure/agent/analysis/meeting.py` · `infrastructure/llm/localized_schema.py`(신규) | 출력 스키마를 그대로 보내고 `_parse`가 그대로 검증한다 | 영어 생성기만 스키마의 설명과 enum 값을 `code/meeting/schema/…`로 바꿔 보낸다. 받은 JSON은 검증 전에 영어 라벨을 한국어 정본 값으로 되돌린다. `outputs/*`·`meeting_links.py`의 출력 타입은 그대로다 |
| `src/heymoa/infrastructure/agent/analysis/meeting_links.py` · `rendering/meeting_relation_pairs.py` · `agent/live/link/relate_checks.py` | 입력 머리와 검사 질문이 한국어 상수 | 렌더 함수가 `labels=` 키워드(기본 한국어 상수)를 받고, 영어 생성기·linker가 영어를 넘긴다 |
| `src/heymoa/infrastructure/policies/phrases/en.yml` | 공통 키 + `chat/tool/*` | `code/…` 영어 키를 더한다. **`ko.yml`은 바꾸지 않는다** |
| `src/heymoa/infrastructure/policies/prompts/en/analysis.yml`(신규) · `prompts/en/live.yml` | 7개 키가 없다 | 영어판 |
| `src/heymoa/infrastructure/policies/loading.py` · `policies/code_texts.py`(신규) | 폴더가 없으면 빈 묶음 | `load_policies`는 폴더·파일이 없으면 실패한다. 한국어가 아니면 `chat.progress`를 그 언어의 `code/chat/progress/*`로 채운다(`ProgressLines` 타입과 yml 절은 그대로다). `load_languages(path)`는 두 가지를 대조한다. 첫째, 두 언어의 공유 키 집합이 같다. 둘째, 영어의 `code/` 키가 `code_texts()`와 정확히 같다 |
| `src/heymoa/infrastructure/llm/db_prompts.py` · `container/adapters.py` | 이름 그대로 조회한다 | `DbPrompts(…, prefix="")`. 영어는 `"en:"`이다. `build_prompts`가 `prefix=` 키워드를 받는다 |
| `src/heymoa/infrastructure/agent/languages.py`(신규) | — | `ByLanguageAgentRunner`·`ByLanguageContextClassifier`·`ByLanguageMeetingGeneration`·`ByLanguageAgendaSettler`·`ByLanguageRelationLinker`. 각자 `Mapping[Language, port]`를 받아 입력 DTO의 언어로 고르고, 언어가 빠진 표로는 만들어지지 않는다 |
| `src/heymoa/infrastructure/container/__init__.py` · `lanes.py` · `analysis_lanes.py` · `live_lanes.py` | `Policies` 한 벌로 한 번 조립한다 | `container(settings, policies)`의 모양을 유지한다. 인자가 없으면 `load_languages()`로 두 언어를 읽는다. `Policies` 하나를 주면 그 수치를 두 언어가 함께 쓰고, 언어 묶음(지시문·문구·진행 줄)만 패키지의 영어로 갈아 끼운 영어 한 벌을 더한다. 언어마다 구성요소를 한 번 만들어 위 선택 구현으로 묶는다. 노트 삭제 재연결은 한국어로만 조립한다. `Container`에 영어 실패 문구 필드(기본 빈 표)를 더한다 |
| `scripts/activate_prompts.py` · `.github/workflows/deploy.yml`(주석) · `docs/design/serving.md` | 한국어만 등록한다 | 한국어는 그대로, 영어는 `en:` 이름으로 함께 등록한다 |
| `tests/e2e/pair/test_chat_lane.py` · `test_heymoa_writes.py` · `test_prompt_versions.py` · `test_language_lanes.py`(신규) | 언어 없는 경우만 있다 | 영어 경우를 추가한다(9단계). 승인 준비 fixture는 아래 계약 보완을 적용한다 |

## 번지는 범위

「가두는 규칙」 전의 첫 plan과 지금을 비교한다. 신규 파일을 포함한 소스 파일 수다.

| 층 | 규칙 전 | 규칙 후 | 줄어든 것 |
|---|---|---|---|
| presentation·진입점 | 5 | 5 | — |
| domain | 1 | 1 | — |
| application | 13 | 13 | `policies/chat.py`(진행 줄 타입 삭제)가 빠지고 `policies/failures.py`가 들어왔다 |
| infrastructure 코드 | 33 | 34 | `profiles.yml`·`progress_lines.py`·`rendering/plan.py`·`outputs/relation_pairs.py`·`outputs/assignment.py`가 빠졌다. `card_texts.py`·`localized_schema.py`·`code_texts.py`·`analysis/meeting.py`가 들어왔다 |
| 정책 yml | 4 (`ko.yml` 포함) | 3 (`ko.yml` 없음) | 한국어 문구 파일을 건드리지 않는다 |
| scripts·CI·문서 | 4 | 3 | `measure_chat_latency.py`가 빠졌다(`container` 모양 유지) |
| 테스트 더블 | 1 | 0 | `tests/doubles/assembly.py`는 그대로다 |
| **합계** | **61** | **59** | |

파일 수 차이는 작다. 줄어든 것은 **바뀌는 내용**이다.

- 한국어 문구는 한 글자도 옮기지 않는다.
- 위치 인자 시그니처를 바꾸는 함수가 없다.
- 도구 모듈은 리터럴을 감싸기만 한다.

**초기 계획의 기존 테스트 변경은 다음 한 건이다.** 10-27 사용자 승인으로 pair의 한국어 카탈로그 필터·공개 승인 준비 fixture와 Ragas 평가 API도 보완한다. 한국어 기대 문구·값은 유지한다. `tests/unit/infrastructure/policies/test_manifest.py`의 `test_파일이_없는_언어는_빈_묶음이다`다. 이 테스트는 영어 폴더가 없을 때 빈 묶음이 된다고 고정한다. spec이 「기동 실패」로 뒤집은 영어 동작이고, 한국어 동작이 아니다. 「없는 언어는 기동을 막는다」로 바꾼다.

규칙 전 plan에서 바뀌었을 기존 테스트는 다음과 같다.

- `default_catalog` 호출 31개 파일
- `ProgressLines`를 쓰는 채팅 정책·진행 줄 테스트
- 요청 DTO를 직접 만드는 테스트 약 10개
- `screen_name`·`wording` 테스트
- 분석 출력 파서 테스트

지금은 모두 그대로다. 나머지 테스트 변경은 영어 경우를 새로 더하는 것뿐이다.

## 순서

```mermaid
flowchart LR
    S1["1 요청 언어 수신"] --> S2["2 docs 계약"]
    S3["3 분석·실시간<br/>영어 경계"] --> S4["4 영어 지시문 7개"]
    S4 --> S5["5 기동 키 대조"]
    S6["6 채팅 화면<br/>영어 문구"] --> S5
    S7["7 `en:` DB 지시문"] --> S8
    S1 --> S8["8 언어별 조립<br/>요청별 선택"]
    S5 --> S8
    S8 --> S9a["9a 채팅 영어 짝"]
    S8 --> S9b["9b 분석·실시간 영어 짝"]
    X["APP-1299 server 이미지"] -.-> S9b
```

1·3·6·7은 서로 독립이다. 1단계만 배포해도 안전하므로 가장 먼저 한다. 그러면 APP-1299가 나머지를 기다리지 않고 수신 호환성을 확인할 수 있다.
**모든 단계의 공통 검증은 기존 테스트가 고치지 않은 채로 초록이라는 것이다.** 한국어 테스트를 고쳐야 하면 멈춘다.

### 1. 요청 언어 수신 필드

- 바꾸는 것: 세 수신 모델과 `SnapshotBody`에 선택 필드 `language`를 더하고 DTO로 넘긴다. 모든 DTO 필드는 기본값이 `KO`다. 아직 아무것도 언어로 고르지 않는다
- 검증: `uv run pytest tests/unit/presentation tests/unit/infrastructure/server -m "not eval and not integration and not e2e and not benchmark" -q`. 새 테스트로 다음을 본다. 필드가 없으면 `ko`이고 `en`은 그대로 들어온다. 모르는 값은 거절된다. `language`를 더한 회의 본문의 `input_version`이 더하기 전과 같다. 이 명령 안에서 `test_contract.py`가 docs `origin/main`에 대해 초록이다
- 되돌리기: 이 커밋 revert. 배포 뒤 server가 값을 보내기 시작했으면 server를 먼저 되돌린다

### 2. docs 계약 반영 (docs 레포)

- 바꾸는 것: `openapi3-ai.yml`의 세 요청 스키마에 `language`를 인라인 `type: string`·`enum: [ko, en]`·`default: ko`로 더한다. component는 새로 만들지 않는다. `CreateMeetingAnalysisRequest`의 설명을 「inputs 밖, inputVersion 밖, 요청 ID마다 캡처 때 고정」으로 고친다. `GET /internal/v1/prompts`의 이름 설명에 `en:`을 적는다. `contracts/README.md`의 표 줄을 갱신한다. spec 브랜치 `docs/app-1298/request-language`에 올린다. heymoa-ai 운영 배포 전에 docs main에 있어야 한다(spec)
- 검증: `DOCS_CONTRACT_REF=origin/docs/app-1298/request-language uv run pytest tests/unit/presentation/test_contract.py -q`
- 되돌리기: docs 커밋 revert

### 3. 분석·실시간 영어 경계

- 바꾸는 것: 신규 `llm/localized_schema.py`에 둘을 둔다. 하나는 출력 JSON 스키마의 설명과 enum 값을 경로별 영어 문구로 바꾸는 함수다. 다른 하나는 받은 JSON의 영어 라벨을 한국어 정본 값으로 되돌리는 함수다. `meeting.py`의 스키마 생성과 `_parse`가 영어 생성기일 때만 이 둘을 부른다. 대응표는 `code/meeting/schema/<출력>/…`이고, `meeting_links`의 관계·단계 값, `relation_pairs`의 예/아니오/모름, `assignment`의 설명이 여기에 든다. 입력 렌더(`meeting_links.py`·`meeting_relation_pairs.py`·`relate_checks.py`)는 `labels=` 키워드를 받는다. 영어 키는 이 단계에서 `en.yml`에 채운다
- 검증: `uv run pytest tests/unit/infrastructure/agent tests/unit/infrastructure/rendering tests/unit/infrastructure/llm -m "not eval and not integration and not e2e and not benchmark" -q`. 기존 테스트는 그대로 둔다. 새 테스트로 다음을 본다. 영어 스키마에 한글이 없다. 영어 라벨로 된 모의 응답이 한국어 정본 값의 출력 객체로 해석된다. 대응표에 없는 영어 값은 지금처럼 검증 실패다
- 되돌리기: 이 커밋 revert. 한국어 경로는 이 함수를 부르지 않는다

### 4. 빠진 영어 지시문 7개 번역

- 구현 중 확인(10-27): 기존 `en/summary.yml`의 `meeting/agenda-chain`도 한국어 출력 라벨 셋과 `후보:`를 지시한다. 3단계의 영어 스키마·입력과 맞추기 위해 이 영어 지시문의 라벨·입력 머리만 함께 번역한다. 판단 규칙과 한국어 원문은 바꾸지 않는다.

- 바꾸는 것: 신규 `prompts/en/analysis.yml`에 `meeting/assignments`·`meeting/deletion-reconnection`·`meeting/relation-candidate`·`meeting/relation-pairs`·`meeting/relation-verify`를 쓰고, `prompts/en/live.yml`에 `live/relate_inline`·`live/agenda_close`를 쓴다. APP-1297 원칙대로 문장 단위로 충실히 옮긴다. 글자 수와 예시는 영어에 맞게 고쳐도 되고 규칙은 유지한다. 출력 값은 3단계의 영어 라벨로 부른다. `meeting/deletion-reconnection`은 키 집합을 맞추는 용도이고, 실행 경로는 한국어를 유지한다
- 검증: `uv run pytest tests/unit/infrastructure/policies -m "not eval and not integration and not e2e and not benchmark" -q`. 새 테스트로 다음을 본다. 영어 지시문 키 집합이 한국어와 같다. 영어 지시문이 언급하는 출력 값이 3단계 대응표 안에 있다
- 되돌리기: 이 커밋 revert

### 5. 언어 묶음 기동 검사

- 바꾸는 것: `load_policies`는 언어 폴더나 문구 파일이 없으면 실패한다. `load_languages(path)`는 다음을 대조한다. 지시문 키 집합이 같아야 한다. `chat/tool/`·`code/`를 뺀 문구 키 집합이 같아야 한다. 영어 `code/` 키가 `code_texts()`와 정확히 같아야 한다. `code_texts()`는 3·6단계의 키 목록과 `failures.py`의 코드 목록을 모은다. 영어 진행 줄을 `ProgressLines`에 채우는 일도 여기서 한다. `test_파일이_없는_언어는_빈_묶음이다` 하나를 「없는 언어는 기동을 막는다」로 바꾼다
- 검증: `uv run pytest tests/unit/infrastructure/policies -m "not eval and not integration and not e2e and not benchmark" -q`. 다섯 경우를 본다. 패키지 묶음이 통과한다. 영어 지시문 키 하나가 빠지면 실패한다. 영어 `code/` 키 하나가 빠지면 실패한다. `en` 폴더가 없으면 실패한다. 한국어 `chat.progress`가 yml 값 그대로다
- 되돌리기: 이 커밋 revert

### 6. 채팅 화면의 영어 문구

- 구현 중 확인(10-27): 승인 노드는 카탈로그의 카드 생성 문맥이 끝난 뒤 `summary_of`를 부른다. `providers/nodes/approval.py`에서 카탈로그 문구를 선택 인자로 넘겨 일괄 승인 건수도 영어로 만든다.

- 구현 중 확인(10-27): 전체 카탈로그를 확인하니 `tools/heymoa/reads.py`의 단계 카드 18개도 `op.label`을 한국어로 내보낸다. 모델용 결과 본문은 그대로 두고 `summarize_read`·`describe_read`에서 이 카드 머리만 `code/chat/card/read/*`로 고른다.

- 구현 중 확인(10-27): `rendering/plan.py`의 완료 진행 줄도 한국어 상태 이름을 직접 사용한다. 이 함수에 선택 문구 인자를 더해 `code/chat/plan/status/*`를 사용하고 기본 한국어 상수는 유지한다. 앞 표에서 이 파일이 빠졌다는 설명보다 이 보정을 우선한다.

- 바꾸는 것:
  - 도구 카드: 카탈로그가 `phrases`를 받고 `summarize_call`·`card_call`이 문맥 변수로 넘긴다. 도구 본문은 리터럴만 `card_text`로 감싼다.
  - 진행 줄: 영어 runner의 정책에 5단계가 채운 값이 든다.
  - 실패: `session._report_failure`와 `TurnRunService._fail`이 턴 언어가 영어일 때만 `TurnFailed.message`에 `code/chat/failure/<코드>`를 넣는다.
  - 종류 라벨: 영어 runner가 `kinds`를 넘기고 내부 용어를 세지 않는다.
  - `plan` 결과: 영어 문구를 `unavailable=`로 넘긴다.

  이 단계까지 container는 한국어만 조립한다
- 검증: `uv run pytest tests/unit/infrastructure/agent/chatbot tests/unit/infrastructure/tools tests/unit/application/chatbot tests/unit/presentation -m "not eval and not integration and not e2e and not benchmark" -q`. 기존 테스트는 그대로 둔다. 새 테스트로 다음을 본다. 영어 문구로 만든 카탈로그에서 모든 도구의 대표 인자 카드·요약에 한글이 없다. 영어 실패(한도 초과·일시 오류·바깥 `ContextUnavailableError`)의 문구가 영어이고 실패 코드는 그대로다. 영어 `GraphEvents`가 번호를 영어 종류 라벨로 바꾸고 내부 용어 수를 내지 않는다
- 되돌리기: 이 커밋 revert

세션이 직접 내는 고정 안내 셋(`session.py`의 `NO_ANSWER`·`TOO_LONG`·`TEMPORARY`)은 코드가 같아도 뜻이 달라 영어에서 각자 `code/chat/failure/no_answer`·`too_long`·`temporary` 문구를 쓴다. 바깥에서 올라온 `DomainError`만 `code_of` 코드별 문구로 바꾼다. 그래서 「대화가 너무 김」 같은 안내가 영어에서 `INTERNAL` 문구 하나로 뭉치지 않는다.

### 7. 언어별 DB 지시문과 등록

- 바꾸는 것: `DbPrompts`에 `prefix=` 키워드를 두고 기본값은 `""`이다. 지정 버전·활성 버전·yml 대체가 모두 접두 이름과 그 언어의 묶음 안에서만 일어난다. `activate_prompts.py`는 두 언어를 한 번에 등록하고, 영어는 `en:` 이름이다. `deploy.yml`의 명령은 그대로이고 주석 ④만 고친다
- 검증: `uv run pytest tests/unit/infrastructure/llm/test_db_prompts.py tests/unit/scripts/test_activate_prompts.py tests/unit/infrastructure/deploy/test_deploy_workflow.py -m "not eval and not integration and not e2e and not benchmark" -q`와 `uv run pytest tests/integration/test_prompt_versions.py -m "integration and not eval"`. 새 테스트로 다음을 본다. 영어가 `en:` 활성 버전을 읽는다. 영어 활성 버전이 없거나 DB 조회가 실패하면 영어 yml을 쓰고 한국어는 읽지 않는다. 영어 지정 버전이 없으면 실패한다. 등록 뒤 한국어 이름의 활성 버전과 이력이 그대로다
- 되돌리기: 이 커밋 revert. 배포 뒤라면 `en:` 행이 남지만 아무도 읽지 않는다

### 8. 언어별 조립과 요청별 선택

- 구현 중 확인(10-27): 안건·관계 입력 빌더가 snapshot 언어를 버리고 있어 같은 snapshot에서 명제와 언어를 함께 반환하도록 연결한다. 영어 쓰기의 결과 요약·거절 안내와 카드 지문 재계산도 영어 문구를 사용하도록 보정한다. 쓰기 요청 본문과 기존 한국어 경로는 유지한다.

- 바꾸는 것: 신규 `agent/languages.py`의 다섯 선택 구현을 둔다. container는 언어마다 지시문 원천, runner, 분류기, 회의 생성, settler 둘, linker를 기동 때 한 번 만들어 묶는다. 언어와 무관한 자원은 한 벌을 나눠 쓴다. 채팅 라우터는 `admit`에 언어를 넘기고 `main`은 영어 실패 문구를 넘긴다
- 검증: 단위는 `uv run pytest tests/unit/infrastructure/agent/test_languages.py tests/unit/infrastructure/container -m "not eval and not integration and not e2e and not benchmark" -q`다. 통합은 `uv run pytest tests/integration/test_chat_stream.py tests/integration/test_tool_approval.py tests/integration/test_meeting_execution.py tests/integration/test_live_context_dispatch.py tests/integration/test_live_link_threads.py -m "integration and not eval"`로 직렬 실행한다. 영어 경우는 새 테스트 함수로만 더하고, 두 언어 묶음은 그 테스트 안에서 만든다(`tests/doubles/assembly.py`는 그대로). 확인할 것은 다섯이다. 언어 없는 턴이 한국어 이름을 쓴다. ko → en → ko를 번갈아 보내면 각 턴의 지시문과 문구가 자기 언어다. 서버에서 고정한 영어 대화의 승인 재개에도 같은 `en`을 보내면 프레임이 영어다. 언어 전환 격리는 서로 다른 대화로 검증한다. 요청 처리 중 조립 함수가 다시 불리지 않는다. `en` 작업과 `en` snapshot이 영어 구성요소를 부른다
- 되돌리기: 이 커밋 revert면 한국어 한 벌로 돌아간다. 1단계의 수신은 남는다

### 9. 짝 검사 영어 경우

- 사용자 확인(10-27): `test_prompt_versions.py`의 기존 전체 목록 대조는 한국어 목록에 한정해 원래 이름·버전을 그대로 검사하고, 영어 전체 목록 대조를 별도 함수로 추가한다. 기존 한국어 검증을 제거하거나 기대 버전을 바꾸지 않는다.

- 9a. 채팅 짝은 ai를 직접 부르므로 지금 더한다. `test_chat_lane.py`에 `en` 턴, `test_heymoa_writes.py`에 `en` 승인 재개를 더한다. `test_prompt_versions.py`에서는 `en:` 활성 버전을 대조한다. 검증은 `uv run pytest tests/e2e/pair/test_chat_lane.py tests/e2e/pair/test_heymoa_writes.py tests/e2e/pair/test_prompt_versions.py -m "pair and not eval"`
- 9b. 회의 뒤 분석과 실시간은 server가 `notes.language`를 실어야 한다. APP-1299 작업 이미지로 새 `test_language_lanes.py`에서 영어 회의를 검증한다. notes.language를 합성 seed에 설정한 뒤 실제 분석 본문·snapshot·선택 프롬프트를 확인한다. 대화·회의 최초 언어 저장 정책 자체는 server 검사로 구분한다
- 되돌리기: 테스트 추가만이라 revert

## 마지막 관문

8단계와 9a 뒤 아래를 한 번 돌린다. APP → PRO는 PR 없이 합치므로 CI가 없다. **여기서 안 걸리면 아무 데서도 안 걸린다.** 먼저 `git diff --stat origin/pro-66/웹-국제화 -- tests/`로 기존 테스트 변경이 승인 범위(`test_manifest.py`, pair의 한국어 카탈로그 필터·공개 승인 준비 fixture, Ragas 평가 API)에 한정됐는지 확인한다.

1. `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`
2. `uv run pytest -m "(integration or e2e) and not eval and not pair"`. 공유 DB를 쓰므로 `-n` 없이 직렬로 돌린다
3. `uv run pytest -m "pair and not eval"`. `heymoa-app:local`이 없으면 실패로 보고 통과로 치지 않는다. 9b는 APP-1299 이미지로 다시 돌리고, PRO → `dev`는 9b 통과 뒤에 간다
4. 2단계 계약이 아직 main 전이면 `DOCS_CONTRACT_REF=origin/docs/app-1298/request-language uv run pytest tests/unit/presentation/test_contract.py -q`

## 안 하는 것

- 사용자 결정(10-27): 채팅은 첫 메시지의 언어를 서버가 대화에 고정한다. 기존 대화는 ko이며 설정 변경은 새 대화부터 적용한다. 승인 재개도 고정 언어를 보낸다. AI는 서버가 보낸 언어를 고르고 따로 저장하지 않는다. 이 결정은 이전의 재개 요청 시점 계정 언어 문장보다 우선한다.

- 한국어 문구를 `ko.yml`로 옮기지 않는다(사용자 결정 10-26, spec 문장은 마감 때 고친다)
- `ProgressLines` 타입과 `profiles.yml`의 `progress` 절을 지우지 않는다
- 채팅 제목은 이미 질문 언어를 따른다(spec)
- 노트 삭제 재연결과 프로젝트 분석은 한국어로 실행한다(spec)
- 채팅 도구 결과 본문의 모델 입력 라벨(`tools/heymoa/*_reads.py`·`query_reads.py`·`read_output.py` 등 약 80줄)은 화면에 나가지 않고 spec 표에도 없어서 옮기지 않는다
- 영어 내부 용어 목록과 지표는 운영 데이터를 본 뒤 정한다(spec)
- `admit` 단계의 HTTP 거절 문구(`DrainingError`·`CapacityError`·`turn_lock.BUSY`)는 server가 사용자 문구로 바꾸는 자리라 두지 않는다
- `tool_texts.py`의 스키마 치환과 3단계 `localized_schema.py`는 비슷하지만 합치지 않는다. 합치면 채팅 도구 바인딩까지 번진다
- 큐에 남은 `language` 든 요청을 위한 호환 코드는 두지 않는다(spec)

### 추가 범위: Ragas 사용 중단 API 교체 (사용자 요청 10-27)

- collections의 Faithfulness·AnswerRelevancy와 llm_factory로 교체한다. 판정 모델과 문턱은 유지하고 반환값은 MetricResult.value를 읽는다. 임베딩의 provider 허용 목록과 timeout을 보존한다.
- 유료 평가 없이 warning을 오류로 취급하는 수집 검사와 로컬 HTTP 대역으로 요청·채점 배선을 확인한다. API 전환으로 과거 점수와 직접 비교하지 않는다.

### 짝 검사 준비 계약 보완 (10-27)

- fake-model의 SettleOutput 자유 번호와 RelateChecks JSON 출력은 현재 제품 계약으로 맞춘다. 영어 입력 머리도 인식하되 의미 품질 평가는 하지 않는다.
- 서버가 확인한 공개 회의 확정 계약에 맞춰 approved fixture가 GET review → 결정·할 일 projectSelected PATCH → 최신 reviewVersion으로 확정한다. projectSelectionConfirmed=true를 보내고 각 단계 실패를 즉시 단언한다. 한국어 기대 결과와 문구는 바꾸지 않는다.
