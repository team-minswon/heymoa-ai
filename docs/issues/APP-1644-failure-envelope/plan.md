# APP-1644 실패 봉투 판독 한 벌 · 라우터 가드

부모: [APP-1632](../APP-1632-heymoa-ai-refactor/plan.md). 동작이 바뀌는 부분(시간 초과 코드 · 한국어 문구 · 계약 대조)은 APP-1662 로 나눴다.

| 전 | 후 |
|---|---|
| 실패 봉투 `error.code` 를 읽는 함수 세 벌(`callback_rejection` · `meeting_requests` · `knowledge_request`) | `server/schemas/envelope.py` 의 `error_code` 한 벌. `knowledge_request` 는 봉투 모양을 먼저 보고 같은 함수를 부른다 |
| 라우터가 `HTTPException` 을 만들어도 막는 것이 없음 | AST 가드 테스트. 코드 · 상태는 `exception_handlers.py` 의 표가 정한다 |

엄격하게 읽는 실시간 lane(`live_responses.parse_body(AppErrorResponse)`)은 계약 어긋남을 잡는 자리라 그대로 둔다.

## 하지 않는 것

- httpx 예외를 손으로 옮기는 블록을 `@error_mapped` 로 바꾸는 것. 블록마다 경로를 메시지에 싣고 순서가 뜻을 갖는다(연결 실패 → 재시도, 전송 실패 → 적용 결과 모름). 표로 바꾸면 그 문맥이 사라진다
