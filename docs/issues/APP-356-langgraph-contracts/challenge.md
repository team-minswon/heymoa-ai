# LangGraph 계약 정리 — 설계 반박

## 무엇을 봤나 <!-- challenger -->

프롬프트가 실어 준 「지금 상태」와 「제안하는 설계」 넷을 사실로 받고, 거기 안 적힌 것만 열었다.

- 사건 경로 전부: `src/heymoa/infrastructure/agent/stream/events.py`, `stream/roles.py`,
  `builder.py`, `branches/refusal.py`, `branches/handoff/collect.py`, `tool_output.py`,
  `providers/nodes/approval.py`, `context/history.py`
- 사건이 나가는 끝: `src/heymoa/presentation/schemas/events.py`(`tool_call_result.summary`가
  UI용인지), `src/heymoa/infrastructure/tools/catalog.py`(`contract_name`이 모르는 이름에 무엇을 하나)
- 세션과 재개: `src/heymoa/infrastructure/agent/session.py`,
  `src/heymoa/application/services/chat_message.py` — 재개가 정말 같은 세션 안인가
- 재시도: `analysis/timeouts.py`, `analysis/__init__.py`,
  `.venv/lib/python3.12/site-packages/langgraph/_internal/_retry.py`(`default_retry_on` 실물),
  `docs/decisions/2026-07-31-no-analysis-concurrency-cap.md`, `src/heymoa/infrastructure/llm/registry.py`
- `_text` 다섯 벌 중 셋(`stream/events.py`, `orchestrator/model.py`, `providers/nodes/model.py`)과
  그 값을 받는 자리(`TURN_CONTENT` → `session.py:120-123`)
- messages 스트림이 무엇을 싣는지: `.venv/.../langgraph/pregel/_messages.py`
- import 방향 계약: `pyproject.toml` 131-206
- `tests/unit/infrastructure/agent/chatbot/test_stream_events.py` 앞부분
- `docs/issues/APP-356-langgraph-contracts/spec.md` 전문

안 연 것은 아래 「안 본 것」에 적었다.

## 반박 <!-- challenger -->

### 1. 재시도 목록을 직접 적는 것은 넓히기가 아니라 좁히기다. 429가 그 구멍으로 빠진다

- **갈래**: 호랑이
- **심각도**: 치명
- **무엇이 깨지나**: 분석 접수가 겹쳐 섹션 노드들이 동시에 게이트웨이를 때릴 때. 지금은
  429가 섹션 재시도(backoff 2.0 + jitter)에 먹혀서 대개 두 번째 시도에 통과한다. 설계대로
  "타임아웃·연결 실패·5xx만 True"로 바꾸면 429는 `worth_retrying`이 False를 돌려주고 그 섹션이
  첫 실패로 끝난다. 사용자에게는 callback에 섹션 하나가 빈 채로 나간다.
- **근거**:
  - `.venv/.../langgraph/_internal/_retry.py:1-29` — `default_retry_on`의 마지막 줄이
    `return True`다. `ConnectionError`와 5xx는 이미 True이고, `ValueError`·`TypeError`·`OSError`
    등 deny 목록만 False다. **나머지는 전부 재시도한다.** 즉 "5xx·연결 실패를 새로 재시도 대상에
    넣는다"는 전제가 틀렸다 — 이미 들어 있다. 실제 변화는 **allow-list로 좁히는 것**이고,
    그때 빠지는 대표가 `openai.RateLimitError`(429)다.
  - `src/heymoa/infrastructure/llm/registry.py:6,22-26` — 모델은 `ChatLiteLLM`이다. litellm은
    provider 오류를 openai 예외 타입으로 올리므로 429는 `openai.RateLimitError`로 온다.
    이 타입은 deny 목록 어디에도 안 걸려서 오늘은 True다.
  - `docs/decisions/2026-07-31-no-analysis-concurrency-cap.md:23-25` — active ADR이
    "rate limit은 429로 오고, **섹션 재시도가 그것을 먹고**"를 근거로 동시 실행 상한을 안 둔다.
    같은 문서 33행의 되돌리는 조건은 "429가 섹션 재시도를 **다 태우고** 실패로 끝난다"인데,
    재시도가 아예 안 일어나면 이 신호는 영영 관측되지 않는다. **상한 없는 동시 실행을 떠받치던
    받침을 빼면서 ADR은 안 고치는 설계다.**
- **어떻게 피하나**: 셋 중 하나다. ① 사설 import만 걷어내고 판정은 `default_retry_on`과 같은
  모양("deny 목록 + 기본 True")으로 우리 파일에 옮겨 적는다. 30줄이고 계약도 아니다.
  ② allow-list로 갈 거면 `openai.RateLimitError`를 명시적으로 넣고 ADR의 근거 문단을 같이 고친다.
  ③ 어느 쪽이든 "429가 재시도된다"를 단위 테스트 한 줄로 못박는다.
- **아닌 걸로 판명되는 확인**: 게이트웨이의 429가 우리 코드에 무슨 타입으로 도착하는지. 만약
  `httpx.HTTPStatusError(429)`로 온다면 오늘도 `default_retry_on`이 5xx만 보므로 False였고,
  이 반박은 "달라지는 게 없다"로 죽는다. `infrastructure/llm/models.py`가 litellm에 넘기는
  옵션(`num_retries`·`max_retries`)에 이미 재시도가 켜져 있어도 그림이 달라진다 — 그때는 반대로
  **재시도가 두 겹(litellm × RetryPolicy)**이라 과금이 곱해지는 문제가 따로 생긴다.

  좁히기가 사 오는 것도 하나 있다. 지금은 `openai.BadRequestError`(400, 컨텍스트 초과 등)도
  재시도된다. 그건 두 번 불러도 같으니 빼는 게 맞다. 목표를 "429는 남기고 400은 뺀다"로
  다시 쓰면 설계가 산다.

### 2. `_started` 가드는 카드를 닫아 주지만, 닫는 문구가 모델용 지시문이다

- **갈래**: 호랑이
- **심각도**: 높음
- **무엇이 깨지나**: 모델이 없는 도구 이름을 지어내면 `refusal` 노드가 `ToolMessage`를 낸다.
  설계대로 `runs_tools`를 없애면 그 `ToolMessage`가 이제 `tool_call_result`로 나간다. 그런데
  그 content는 사용자를 향해 쓴 문장이 아니라 **모델에게 다시 부르라고 시키는 문장**이고,
  거기에 우리 도구 이름 목록이 통째로 들어 있다.
- **근거**:
  - `branches/refusal.py:23-26,41` — `REFUSED`가 "…부를 수 있는 도구: {known}"이고,
    `builder.py:88-97`의 `_known`이 직결 도구 `model_name`과 핸드오프 도구 이름을 전부 채운다.
  - `stream/events.py:114-126` — `_finished_event`가 그 content를 `_UUID.sub` 한 번만 거쳐
    `summary`에 200자까지 그대로 싣는다. UUID만 지우지 도구 이름은 안 지운다.
  - `presentation/schemas/events.py:150` — `ToolCallResult.summary`는 사용자에게 보이는 자리다.
    같은 파일 104행이 `tool_call_start.summary`를 "UI 표시용 한 줄"로 못박고 있다.
  - `tools/catalog.py:51-54` — `contract_name`은 모르는 이름을 그대로 돌려준다. 그래서 카드
    제목은 모델이 지어낸 이름이고, 본문은 우리 도구 명단이다.
  - `branches/handoff/collect.py:17,30-38` — `ONE_AT_A_TIME`도 같은 경로로 나간다.
  - `stream/events.py` 파일 상단 docstring과 `roles.py:3-4`가 "사용자에게 보일 자리에 내부
    식별자를 싣지 않습니다"를 명시한다. 이 설계는 그 문장을 어긴다.
- **어떻게 피하나**: 카드를 닫는 것과 무엇으로 닫는지를 나눈다. `refuse()`가 만든 것에는
  `ToolResult`(artifact)로 사용자용 한 줄을 같이 싣거나, `_finished_event`가 artifact 없는
  `status="error"` 메시지의 summary를 정해진 문구로 갈아 끼운다. spec의 성공 기준에
  "거절 카드의 summary에 도구 이름 목록이 안 들어간다"를 판정 가능한 항목으로 넣어야 한다.
- **아닌 걸로 판명되는 확인**: server나 web이 `tool_call_result.summary`를 안 그리고 버린다면
  노출은 없다. `../docs`의 `origin/main` 계약과 web의 소비 지점을 보면 갈린다. 다만 그때는
  "카드가 닫히기만 하면 된다"가 되므로 summary를 통째로 비우는 편이 더 싸다.

### 3. `_text` 다섯 벌 중 하나는 중복이 아니라 스트림 필터다. 합치면 필터가 사라진다

- **갈래**: 호랑이
- **심각도**: 높음
- **무엇이 깨지나**: `stream/events.py:129-134`의 `_text`는 `AIMessageChunk`가 **아니면** ""를
  돌려주고, `messages()`가 그 ""로 조기 반환한다(59-60). 이건 텍스트 추출이 아니라 "토큰 조각이
  아닌 것은 흘리지 않는다"는 게이트다. 나머지 넷은 `AIMessage`를 받는다. `AIMessageChunk`가
  `AIMessage`의 하위라서, 한 벌로 모으면 시그니처는 자연히 `AIMessage`(또는 `BaseMessage`)로
  넓어지고 게이트가 조용히 사라진다. 그러면 노드가 반환한 **완성 메시지**가 `messages` 스트림에서
  다시 `TextDelta`로 나가서 답이 두 벌 흐른다.
- **근거**:
  - `.venv/.../langgraph/pregel/_messages.py:223-246` — `on_chain_end`가 노드 출력을
    `_find_and_emit_messages`에 넘기고, 106-120이 그 안의 **모든 `BaseMessage`**를 messages
    스트림으로 내보낸다. 토큰 조각만 오는 스트림이 아니다. `ToolMessage`도 여기로 온다.
  - 지금 중복을 막는 것은 `_emit`의 `seen` id dedupe(97-104)뿐이다(스트리밍 조각과 완성
    메시지의 id가 같을 때만 통한다). **우리 코드의 계약이 아니라 langgraph 내부 사정이고,
    비스트리밍 호출이나 id를 새로 다는 노드에서는 안 통한다.**
- **어떻게 피하나**: 공유 헬퍼는 `content` 모양만 다루게 하고, `isinstance(chunk, AIMessageChunk)`
  검사는 `messages()` 호출부에 **눈에 보이게** 남긴다. spec의 테스트 표에 "messages 모드로
  완성 `AIMessage`가 오면 `TextDelta`가 안 나간다"를 실패 경로로 넣는다.
- **아닌 걸로 판명되는 확인**: 합친 뒤에도 호출부에 chunk 검사가 남으면 안 물린다. 지금
  설계 문장("다섯 벌을 공유 헬퍼 하나로 모으고")에는 그 조건이 없다.

### 4. 블록 목록 분기는 관측된 결함이 아니다. 지금 돌고 있다면 채팅이 전부 죽어 있어야 한다

- **갈래**: 코끼리
- **심각도**: 높음
- **무엇이 깨지나**: 설계 4번은 "다섯 다 블록 목록이면 빈 문자열을 낸다"를 고칠 결함으로 놓는다.
  그런데 `orchestrator/model.py:62`가 `TURN_CONTENT`에 `_text(response)`를 누적하고,
  `session.py:120-123`이 `TURN_CONTENT`가 비면 `DomainError(NO_ANSWER)`를 던진다. 즉 content가
  블록 목록으로 오고 있다면 **모든 턴이 "답변을 만들지 못했습니다"로 끝나야 한다.** 그런 보고가
  없다면 이 경로는 한 번도 안 돌았고, 고쳐도 무엇이 달라지는지 확인할 방법이 지금 없다.
  거꾸로 실제로 돌고 있다면 이건 리팩토링 항목이 아니라 이 이슈에서 제일 급한 장애다.
- **근거**: `orchestrator/model.py:57-63`, `providers/nodes/model.py:54-64`,
  `session.py:111-124`. 세 파일이 한 줄로 이어져 있다.
- **어떻게 피하나**: 먼저 `profiles.yml`·`sections.yml`에 reasoning/thinking을 켠 노드가 있는지
  본다. 없으면 이 항목은 이번 범위에서 빼고 `type Node` 중복 제거만 한다(그건 순수 정리다).
  있으면 항목의 갈래를 "버그"로 올리고 재현 테스트부터 쓴다.
- **아닌 걸로 판명되는 확인**: 켠 프로필이 하나라도 있고 그 프로필의 턴이 NO_ANSWER로 끝난
  로그가 있으면 코끼리가 아니라 호랑이다.

### 5. spec.md가 템플릿 그대로다. 판정 명령이 하나도 없다

- **갈래**: 코끼리
- **심각도**: 치명(절차)
- **무엇이 깨지나**: `docs/issues/APP-356-langgraph-contracts/spec.md`는 1-107행이 전부
  자리표시자다(11행 `# <이슈 제목>`, 13행의 종류가 안 골라져 있음, 107행
  `- [ ] <무엇이 되면 끝인가> — \`<판정 명령>\``). 설계·검증 전략·테스트 케이스·되돌리는 조건·
  성공 기준이 파일에 없고 프롬프트에만 산다. 리뷰어도 구현자도 다음 사람도 이 파일을 읽고는
  무엇이 되면 끝인지 알 수 없다.
- **근거**: 위 파일 전문을 읽었다. 96-107행을 다시 읽어도 같다.
- **어떻게 피하나**: 네 항목마다 판정 명령을 붙인다. 특히 명령으로 못 가리는 것이 둘이다 —
  ① "상태 키를 바꿔도 스트림이 안 깨진다"는 상수를 실제로 바꿔 봐야 확인되므로 테스트가
  `MESSAGES`를 monkeypatch하는 자기충족 테스트가 되기 쉽다. ② "429가 재시도된다"는 예외를
  손으로 만들어 `worth_retrying`을 직접 부르는 단위 테스트 말고는 방법이 없다.
  둘 다 '불가'가 아니라 **어떻게 판정할지**를 spec에 적어야 한다.

### 6. 성격이 다른 넷을 한 PR에 묶어서 되돌리기가 전부-아니면-전무가 된다

- **갈래**: 코끼리
- **심각도**: 보통
- **무엇이 깨지나**: 1번(사용자에게 보이는 사건 계약), 2번(과금되는 재시도 정책),
  3번(무해한 상수 정리), 4번(다섯 파일 리팩토링 + 동작 변경)은 되돌리는 조건이 서로 다르다.
  2번이 운영에서 문제를 내면(위 반박 1) revert가 1·3·4까지 같이 되돌린다. 반대로 1번을
  급히 내보내고 싶어도 4번의 리팩토링을 기다려야 한다.
- **근거**: 네 항목이 건드리는 파일이 겹치지 않는다 — `stream/*`·`builder.py` /
  `analysis/timeouts.py` / `session.py` / `_text` 다섯 자리. 한 PR로 묶을 기술적 이유가 없다.
- **어떻게 피하나**: 1·2를 먼저 낸다. 사용자에게 보이는 결함과 과금에 닿는 것이 그 둘이다.
  3·4는 뒤에 따로 간다. 최소한 커밋을 항목별로 쪼개고 spec의 「되돌리는 조건」을 항목마다 적는다.

### 7. `runs_tools`를 지워도 "명단이 그래프와 어긋난다"는 실패 양식은 그대로 남는다

- **갈래**: 호랑이
- **심각도**: 보통
- **무엇이 깨지나**: 이번 결함의 뿌리는 `builder.ROLES`의 노드 이름 명단이 실제 그래프와
  어긋난 것이고, 아무 테스트도 그걸 안 봤다. `runs_tools`를 지우면 그 칸 하나가 없어질 뿐
  `answers`·`narrates`에는 같은 함정이 남는다. `providers.MODEL` 상수가 바뀌거나 노드 이름이
  달라지면 narration이 조용히 사라지고, 테스트는 초록이다.
- **근거**: `tests/unit/.../test_stream_events.py:16-31`이 `ANSWERS="orchestrator"` 같은
  자기 상수로 `NodeRoles`를 새로 만든다. `builder.ROLES`를 import하는 테스트가 레포에 없다
  (`grep -rn "ROLES" tests` 결과가 이 파일뿐).
- **어떻게 피하나**: 컴파일된 그래프의 노드 집합에 `builder.ROLES`의 이름이 전부 실재하는지
  보는 테스트를 같이 넣는다. `runs_tools` 제거는 이 테스트가 있어야 안전망이 생긴다.
- **아닌 걸로 판명되는 확인**: 다른 테스트가 `orchestrator.MODEL`·`providers.MODEL` 상수를
  통해 간접적으로 명단을 검증하고 있으면 약해진다. 내가 본 범위에서는 없었다.

### 8. 승인 재개 때 카드가 미아가 된다는 걱정은 안 물린다

- **갈래**: 종이호랑이
- **심각도**: 낮음
- **무엇이 깨지나**: 안 깨진다. "승인으로 프로세스가 끊겼다 재개되면 `_started`가 빈 채로
  `ToolMessage`가 도착해 카드가 안 닫힌다"는 시나리오는 지금 구조에서 못 만든다.
- **근거**: `application/services/chat_message.py:38-50`이 같은 `agent` 세션 안에서 while로
  돌고, 승인 대기(`_decide`, 52-58)도 그 안에서 기다린다. `session.py:126-134`의 `_payload`도
  같은 `GraphSession` 인스턴스에서만 `Command(resume=...)`를 만든다. 즉 재개는 항상 같은
  `GraphEvents`이고 `_started`가 살아 있다. 클라이언트가 끊기면 `aclosing`(41행)이 스트림을
  닫고 그 턴은 버려지므로, 새 요청은 재개가 아니라 새 `HumanMessage`다.
  같은 이유로 `_finished` 중복 방지도 세션 안에서 유효하다.
- **어떻게 피하나**: 할 것 없다. 다만 **끊긴 뒤 checkpoint에 interrupt가 남은 스레드로
  새 메시지가 들어오면 무슨 일이 벌어지는지**는 이 이슈 밖에 있는 별개 구멍이다.
  이번 설계가 그걸 만들지도 고치지도 않는다.

### 9. 공유 `_text`의 자리는 import 방향 문제가 아니다

- **갈래**: 종이호랑이
- **심각도**: 낮음
- **무엇이 깨지나**: 안 깨진다. 다섯 자리가 전부 `heymoa.infrastructure.agent.*` 안이고,
  `pyproject.toml:131-206`의 계약 어느 것도 `agent` 내부를 가르지 않는다
  (`agent → tools → external` 한 방향 계약은 `agent` 밖 경계다). `agent/text.py` 하나면
  `uv run lint-imports`가 통과한다.
- **근거**: `pyproject.toml:158-167`(층 계약이 `heymoa.infrastructure.agent`까지만 본다),
  다섯 파일의 경로.
- **어떻게 피하나**: 위치 논쟁에 시간을 쓰지 않는다. 진짜 위험은 반박 3(의미 병합)이다.

## 안 본 것 <!-- challenger -->

- `../docs`의 `origin/main` 계약(`openapi3-ai.yml`). `git fetch`가 필요해서 안 열었다.
  반박 2의 "summary가 사용자에게 보인다"는 우리 스키마의 설명 문구(`presentation/schemas/events.py:104,150`)에
  기댄 것이고, 원본 계약과 web 소비 지점은 확인 안 했다.
- `profiles.yml`·`sections.yml`. reasoning/thinking을 켠 노드가 실제로 있는지 확인 안 했다.
  반박 4의 갈래가 이것으로 갈린다.
- `infrastructure/llm/models.py`. litellm에 `num_retries`를 넘기는지 안 봤다. 넘긴다면
  재시도가 두 겹이고 반박 1의 비용 계산이 달라진다.
- `providers/nodes/tools.py`와 `branches/direct_tools.py` 본문. `ToolMessage` 생성자는
  `tool_output.py`·`collect.py`·`history.py` 셋뿐이라(전체 grep) 새로 새는 자리가 더 있는지는
  생성자 기준으로만 확인했고, `Command`로 메시지를 넣는 경로는 안 훑었다.
- `test_stream_events.py`의 40행 이후. 지금 어떤 케이스가 있는지는 앞 40줄까지만 봤다.
- 실행은 하나도 안 했다. 위 근거는 전부 읽은 파일과 줄이다.
