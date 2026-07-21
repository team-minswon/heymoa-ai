# contracts — 미러 (손수정 금지)

원본은 [`../../docs/contracts/`](../../docs/contracts/)다. 이 디렉토리는 사본이다.

worktree와 CI에서 형제 리포(`../docs`)에 닿지 못하기 때문에 복사해 둔다.
**여기를 고쳐도 원본이 안 바뀌고, 다음 동기화에 덮어써진다.**
스키마를 바꿔야 하면 원본 리포에서 바꾸고 아래 명령으로 다시 당겨온다.

```bash
cp ../docs/contracts/*.yml ../docs/contracts/agent-chat-flow.md contracts/
```

## 이 서비스가 지켜야 하는 것

| 파일 | 구간 | 이 리포에서의 의미 |
|---|---|---|
| `heymoa-ai.openapi.yml` | server → ai 내부 REST | **우리가 구현해야 하는 API.** `/internal/v1/analyses`(202+callback), `/internal/v1/agent-chats/{chatId}/messages`(SSE) |
| `agent-chat.components.asyncapi.yml` | SSE 이벤트 정의 | **우리가 뱉어야 하는 6개 이벤트의 단일 출처** — message_start · token · tool_call_start · tool_call_result · message_end · error |
| `agent-chat.server-ai.asyncapi.yml` | server ↔ ai 채팅 구간 | 우리가 producer. 이벤트는 components를 `$ref` |
| `agent-chat-flow.md` | 전체 흐름 | web→server→ai 시퀀스와 실패 분기(도구 401은 스트림 계속, 치명 오류만 종료) |
| `agent-chat.web-server.asyncapi.yml` | web ↔ server | 참고용. server가 passthrough라 포맷이 우리와 동일해야 한다 |
| `heymoa-server.openapi.yml` | web → server public REST | 참고용. server 빌드 생성물의 미러 |
| `transcription.asyncapi.yml` | web ↔ server STOMP | 참고용. 우리는 관여하지 않는다 |

설계 근거: [3-서비스 아키텍처 설계 스펙](../../docs/superpowers/specs/2026-07-21-heymoa-service-contracts-design.md)
