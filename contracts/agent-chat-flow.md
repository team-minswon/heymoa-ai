# Agent 채팅 흐름 (heymoa-web → heymoa-server → heymoa-ai)

계약: [heymoa-ai.openapi.yml](heymoa-ai.openapi.yml) · [agent-chat.web-server.asyncapi.yml](agent-chat.web-server.asyncapi.yml) · [agent-chat.server-ai.asyncapi.yml](agent-chat.server-ai.asyncapi.yml)

핵심 구조: **server는 유일한 public edge이자 SSE passthrough 중계자**다.
heymoa-ai가 만든 SSE 이벤트를 변환 없이 web으로 흘려보내고,
중계하면서 히스토리용 메시지만 자기 DB에 저장(tee)한다.

## 1. 정상 흐름 (도구 호출 포함)

```mermaid
sequenceDiagram
    autonumber
    actor U as 유저
    participant W as heymoa-web<br/>(Next.js)
    participant S as heymoa-server<br/>(Kotlin Spring)
    participant SDB as heymoa DB<br/>(server 소유)
    participant A as heymoa-ai<br/>(FastAPI + LangGraph)
    participant ADB as heymoa_ai DB<br/>(checkpoint, pgvector)
    participant EXT as Linear / GitHub API

    U->>W: 메시지 입력
    W->>S: POST /api/agent-chats/{chatId}/messages<br/>{message}
    S->>S: 인증(cookie)·채팅 세션 권한 확인
    S->>SDB: 유저 메시지 저장 (tee 1/2)
    S->>SDB: 연동 도구 refresh token 조회
    S->>S: 단기 access token 발급<br/>(만료 시 refresh)
    S->>A: POST /internal/v1/agent-chats/{chatId}/messages<br/>{message, noteId, toolCredentials}
    Note over S,A: toolCredentials는 로그 마스킹.<br/>AI는 요청 스코프 메모리에서만 사용

    A->>ADB: checkpoint 로드 (멀티턴 상태)
    Note over A: toolCredentials는 LangGraph config로 주입<br/>(state 금지 — checkpoint에 영속화되면 안 됨)

    A-->>S: event: message_start
    S-->>W: (passthrough) message_start
    W-->>U: 응답 시작 표시

    loop LLM 토큰 스트리밍
        A-->>S: event: token {delta}
        S-->>W: (passthrough) token
        W-->>U: 텍스트 실시간 렌더
    end

    A-->>S: event: tool_call_start<br/>{toolCallId, tool: "linear.create_issue"}
    S-->>W: (passthrough) tool_call_start
    W-->>U: "Linear 이슈 생성 중" 표시
    A->>EXT: 도구 실행 (access token 사용)
    EXT-->>A: 결과
    A-->>S: event: tool_call_result<br/>{toolCallId, status: success, url}
    S-->>W: (passthrough) tool_call_result
    W-->>U: 결과 + 링크 표시

    loop 후속 토큰 스트리밍
        A-->>S: event: token {delta}
        S-->>W: (passthrough) token
    end

    A->>ADB: checkpoint 저장 (대화 상태 갱신)
    A-->>S: event: message_end {messageId, content}
    S->>SDB: assistant 응답 전문 저장 (tee 2/2)
    S-->>W: (passthrough) message_end
    W-->>U: 응답 완료
```

## 2. 실패 분기

두 가지 실패는 성격이 다르다 — **도구 실패는 스트림이 계속되고, 치명 오류만 스트림이 끝난다.**

```mermaid
sequenceDiagram
    autonumber
    participant W as heymoa-web
    participant S as heymoa-server
    participant A as heymoa-ai
    participant EXT as Linear / GitHub API

    rect rgb(255, 245, 230)
        Note over W,EXT: (a) 도구 토큰 만료 — 스트림 계속
        A->>EXT: 도구 호출
        EXT-->>A: 401 Unauthorized
        A-->>S: event: tool_call_result<br/>{status: error, summary: "연동 만료"}
        S-->>W: (passthrough) tool_call_result
        Note over A: agent는 실패를 반영해 응답을 이어감.<br/>다음 메시지 요청 때 server가 새 토큰을<br/>보내면 자연 복구
        A-->>S: event: token / message_end (정상 종료)
        S-->>W: (passthrough)
    end

    rect rgb(255, 235, 235)
        Note over W,A: (b) 치명 오류 (LLM 장애 등) — 스트림 종료
        A-->>S: event: error {code, message}
        S-->>W: (passthrough) error
        Note over S: message_end가 없으므로 부분 스트리밍된<br/>assistant 응답은 저장하지 않는다 (tee 안 함)
        Note over W: 에러 표시 + 재시도 UX
    end
```

## 3. 경계 규칙 요약

| 규칙 | 내용 |
|---|---|
| 유일한 public edge | 브라우저는 heymoa-ai에 절대 직접 연결하지 않는다 |
| passthrough | server는 SSE 이벤트를 변환하지 않는다 — 양 구간 포맷 동일 |
| tee | server는 유저 메시지(요청 시)와 `message_end.content`(정상 종료 시)만 저장 |
| 대화 상태 | full state는 AI의 checkpointer 소유. server는 세션 레지스트리 + 표시용 사본만 |
| toolCredentials | server가 발급한 단기 토큰. AI의 요청 스코프 메모리에만 존재 — DB·checkpoint·로그 금지 |
| 실패 경계 | 도구 401 → `tool_call_result(error)` + 스트림 계속 / 치명 오류 → `error` + 스트림 종료 |
