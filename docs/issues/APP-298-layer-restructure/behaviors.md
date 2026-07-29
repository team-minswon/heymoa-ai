# 재작성이 깨뜨리면 안 되는 것

구조는 새로 쓰고 지식은 남긴다. 지금 이 목록의 대부분은 **코드 주석에만** 있다.
주석을 지우기 전에 테스트로 옮긴다. 그게 이 문서의 목적이다.

`상태` 열의 뜻은 이렇다.

- **테스트** 검증하는 테스트가 있다. 재작성 뒤에도 그 테스트가 돌면 된다
- **없음** 검증이 없다. **재작성 전에 테스트를 먼저 쓴다**
- **확인** 있을 것 같은데 대조를 안 했다. 그 단계에서 확인한다

## 크리덴셜과 checkpoint

| 무엇 | 지금 어디에 | 상태 |
|---|---|---|
| `toolCredentials`는 runtime context로만 흐른다. state에도 `configurable`에도 안 넣는다 | `entities.py:45`, `graph.py:368`, `runtime.py:3` | **없음** |
| 크리덴셜은 로그에 마스킹된 형태만 | `routes.py:66` | 확인 |
| 도구 결과(`ToolMessage`)는 checkpoint에 남는다. 그래서 크기 상한이 필요하다 | `spec.py:39`, `result.py:21` | 확인 |
| 주입 컨텍스트(전사·노트 목록)는 checkpoint에 안 남는다. 노드 안 지역 변수다 | `graph.py:9`, `context.py:3` | 확인 |
| `ChatState` 키를 바꾸면 기존 대화가 깨진다 | `graph.py:108` | **없음** |

첫 줄이 제일 위험하다. `get_checkpoint_metadata`가 스칼라를 전부 복사해서 `configurable`에
문자열로 넣어도 영속화된다. 재작성 중에 편의로 넣기 쉽고, 넣어도 아무것도 안 터진다.

## 승인 게이트

| 무엇 | 지금 어디에 | 상태 |
|---|---|---|
| 게이트는 `bind_tools`가 아니라 **실행 노드**에 있다. 바인딩에 걸면 모델이 이름을 지어내 우회한다 | `graph.py:310` | 테스트 |
| 바인딩과 실행이 **같은 도구 집합**을 봐야 한다. 갈라지면 게이트가 뚫린다 | `graph.py:290` | 테스트 |
| `register`를 **알리기 전에** 부른다. 순서가 반대면 먼저 온 승인이 404 | `ports.py:27` | 테스트 |
| 승인 타임아웃은 `REJECTED`다. 오류가 아니다 | `ports.py:31` | 확인 |
| 거절된 도구는 실행되지 않는다. **지키는 방식이 바뀐다** — 옛 코드는 호출을 지웠지만, 새 구조는 같은 `tool_call_id`로 거절 `ToolMessage`를 남긴다. 지우면 대응 없는 tool_call이 남는 순간 깨지고, 남기면 모델이 거절을 기억한다 (agent-design.md) | `graph.py:327` | 확인 |
| `ToolNode`는 이름이 틀리면 등록된 도구 목록 전체를 에러로 알려준다 | `graph.py:292` | 확인 |

## SSE 스트림

| 무엇 | 지금 어디에 | 상태 |
|---|---|---|
| keepalive 15초. server의 유휴 read timeout이 60초라 계약이 정했다 | `routes.py:41` | 테스트 |
| 타임아웃이 소스를 **취소하면 안 된다**. `wait_for`가 아니라 `asyncio.wait` | `routes.py:107` | 테스트 |
| 클라이언트 절단 시 `aclose`를 `CancelScope(shield=True)` 안에서 | `routes.py:135` | **없음**(shield) |
| 실패를 상태 코드로 못 알린다. 헤더가 나간 뒤라 `error` 이벤트로 끝낸다 | `routes.py:3` | 확인 |
| `stream_mode`는 `messages`와 `updates` 둘이 서로 다른 것을 본다 | `graph.py:230` | 확인 |
| 같은 `chatId`로 두 실행이 동시에 돌면 checkpoint가 섞인다. 락으로 직렬화 | `send_chat_message.py:3` | 확인 |

## 분석

| 무엇 | 지금 어디에 | 상태 |
|---|---|---|
| 어떤 이유로 실패했든 callback은 반드시 나간다 | `run_analysis.py:41` | 테스트 |
| `CancelledError`는 위로 올린다. 종료 중에는 callback을 보내지 않는다 | `run_analysis.py:42` | 테스트 |
| 멱등성 캐시 읽기 실패는 삼킨다. DB 장애로 callback을 잃지 않는다 | `run_analysis.py:67` | 테스트 |
| 저장 실패해도 callback이 먼저다 | `run_analysis.py:79` | 확인 |
| 전사 행 폐기는 예외가 아니라 사유 반환. 던지면 행 하나가 요청 전체를 거절시킨다 | `rules.py:22` | 테스트 |
| 폐기한 행은 사유별 개수를 로그에 남긴다. 본문은 남기지 않는다 | `routes.py:44` | 확인 |
| `callbackUrl`이 신뢰 origin이 아니면 내부 토큰을 싣지 않는다 | `notifier.py:9` | 테스트 |
| origin 판정은 한 곳이다. 검증과 토큰 부착이 같은 함수를 쓴다 | `origin.py:3` | 테스트 |
| 포트가 숫자가 아니면 500이 아니라 400 | `origin.py:29` | 확인 |

## 저장소

| 무엇 | 지금 어디에 | 상태 |
|---|---|---|
| 임베딩 재적재는 advisory lock + DELETE/INSERT 한 트랜잭션 | `embeddings.py:63` | 테스트 |
| `note_id`로 지운다. `analysis_id`로 지우면 재분석마다 행이 쌓인다 | `embeddings.py:3` | 확인 |
| 검색은 `note_ids` 안에서만. 이게 워크스페이스 경계다 | `embeddings.py:91` | 확인 |
| 코사인 거리로 정렬. 다른 연산자면 HNSW 인덱스를 안 탄다 | `embeddings.py:97` | 확인 |
| 임베딩 차원(1536)과 마이그레이션 `0003`이 같아야 한다 | `embeddings.py:29` | **없음** |

## 계약과 HTTP

| 무엇 | 지금 어디에 | 상태 |
|---|---|---|
| 검증 실패는 422가 아니라 400 + `ErrorResponse` | `handlers.py:1` | 테스트 |
| 검증 실패 로그에 **입력값을 넣지 않는다**. `loc`과 `msg`만 | `handlers.py:34` | 테스트 |
| 승인 404 본문도 `ErrorResponse`다. 기본 `{detail}`이 아니다 | `routes.py:96` | 확인 |
| 에러 코드는 `CONTEXT_UNAVAILABLE`·`LLM_PROVIDER_ERROR`·`INTERNAL`을 구분한다 | `contract.py` | 확인 |

## LLM

| 무엇 | 지금 어디에 | 상태 |
|---|---|---|
| 프롬프트는 prefix가 앞이다. OpenAI가 앞에서부터 일치하는 구간만 캐시한다 | `models.py:23` | 확인 |
| `stream_usage=True`. 안 켜면 스트리밍에서 토큰 사용량이 사라진다 | `models.py:57` | **없음** |
| vLLM은 키를 안 보지만 클라이언트가 빈 값을 거절해서 더미가 필요하다 | `models.py:11` | 테스트 |
| Langfuse 링크는 `from_messages` + 메시지 인스턴스로. `from_template`은 링크를 깨고 `{}`를 변수로 오해한다 | `graph.py:351` | 확인 |
| 임베딩은 `base_url`을 안 넘긴다. vLLM에 임베딩 엔드포인트가 없으면 404가 조용히 삼켜진다 | `models.py:67` | 확인 |

## 레거시 테스트가 지키고 있는 것 (주석에는 없던 것)

위 표들은 주석에서 캐냈고, 아래는 **테스트에만** 있던 동작이다. 재작성 뒤에도 같은
테스트가 있어야 한다.

| 무엇 | 지금 어디에 | 상태 |
|---|---|---|
| **연동 안 된 provider의 도구는 모델에게 안 보인다.** credentials 유무가 턴마다 바인딩을 정한다 | `test_chat_tools.py` | 테스트 |
| 모델은 `workspace_id`를 못 정한다. 경계 값은 도구 인자가 아니라 주입이다 | `test_chat_tools.py` | 테스트 |
| 도구 출력(ToolMessage)은 토큰(TextDelta)으로 안 샌다 | `test_chat_tools_loop.py` | 테스트 |
| 검색은 `note_ids` 경계 안에서만. 남의 워크스페이스 노트는 못 읽는다 | `test_chat_tools_loop.py` | 테스트 |
| 조회 결과의 UUID는 카드 summary에 없고 모델에게는 간다 | `test_tool_approval.py` | 테스트 |
| 승인 카드는 바뀌는 필드를 보여준다. 지움·담당자·우선순위 포함, 유지되는 것은 제외 | `test_chat_graph.py` | 테스트 |
| 지난 턴의 승인 카드는 현재 대기를 못 푼다 | `test_tool_approval.py` | 테스트 |
| 긴 전사를 반복해 읽어도 프롬프트가 무한히 안 커진다 | `test_chat_tools_loop.py` | 테스트 |
| 2턴이 이어지고 턴마다 컨텍스트를 다시 당긴다 | `test_chat_stream.py` | 테스트 |
| 진행 중 회의는 "요약이 없다"고 적는다 | `test_chat_graph.py` | 테스트 |

## 재작성이 새로 만든 약속

위는 옛 코드에서 캐낸 것이고, 아래는 새 구조가 지켜야 하는 것이다. 옛 코드에는 이런
자리가 없었다.

| 무엇 | 어디 | 상태 |
|---|---|---|
| 승인 자리는 턴 세션에 묶인다. 세션이 닫히면 그 턴이 잡은 것이 전부 치워진다 | `interfaces/approval.py` | **없음** |
| 대기가 취소되면(시간 초과 포함) 그 자리는 즉시 없어진다. 뒤늦은 승인은 404다 | `interfaces/approval.py` | **없음** |
| 소비자가 `aclosing`으로 스트림을 닫는다 | `presentation/sse.py` (아직 없음) | **없음** |
| 서비스도 runner 스트림을 `aclosing`으로 감싼다 | `services/chat_message.py` | **없음** |
| `resume`이 있는 부름은 `TurnStarted`를 다시 내지 않는다 | `interfaces/agent.py` | **없음** |
| 요약이 죽으면 색인 태스크도 접는다 | `services/transcript_analysis.py` | **없음** |
| 기다릴 시간과 "지나면 거절"은 서비스가 갖는다. 게이트는 무한히 기다린다 | `services/chat_message.py` | **없음** |

**위 셋(`aclosing` 둘과 세션)은 한 사슬이다.** 소비자가 안 닫으면 서비스의 `async with`가
안 돌고, 서비스가 안 닫으면 runner의 실행이 안 끊긴다. 하나만 빠져도 나머지가 무의미해서
테스트도 사슬 전체로 써야 한다 — 소비자를 중간에 끊고 승인이 404가 되는지 본다.

## 순서

1. **없음**으로 표시된 다섯에 테스트를 먼저 쓴다. 지금 코드 기준으로 통과해야 한다
2. **확인**을 하나씩 대조해서 테스트 또는 없음으로 바꾼다
3. 그다음 재작성한다. 이 문서의 모든 줄이 테스트로 지켜지는 상태에서 시작한다
4. 재작성이 끝나면 이 문서는 지운다. 테스트가 원본이 되고 문서는 중복이 된다
