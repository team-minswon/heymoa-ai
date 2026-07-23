# 무인 구간에서 제가 대신 정한 것

| 게이트 | 제가 고른 것 | 왜 | 되돌리려면 |
|---|---|---|---|
| 설계 승인 | interrupt를 `aget_state`로 잡습니다 (`updates` 모드를 안 켭니다) | `interrupt`는 `messages` 모드에 안 나옵니다. `updates`를 켜면 APP-76이 "같은 텍스트가 두 경로로 들어온다"고 안 켠 결정을 뒤집게 됩니다 | `updates`를 켜고 `__interrupt__`를 거기서 봅니다 |
| 설계 승인 | 게이트를 **실행 노드**(`_tools`)에 겁니다 | APP-108 리뷰 결론입니다. `bind_tools`에 걸면 모델이 이름을 지어내 부르는 경로로 우회됩니다 | 없습니다. 이건 되돌리면 안 됩니다 |
| 설계 승인 | `approvalId`를 우리가 만들어 `interrupt()` payload에 담습니다 | 재개 요청이 다른 HTTP 요청이라 메모리에만 두면 못 찾습니다. checkpoint에 남아야 합니다 | server가 발급하게 하려면 계약을 고쳐야 합니다 |
| 설계 승인 | E2E를 안 만듭니다 | APP-105·APP-107이 아직입니다 — 승인을 보낼 상대가 없습니다 | server가 붙으면 추가합니다 |
| 설계 승인 | 외부 도구를 HTTP로 직접 부릅니다 (SDK 안 씁니다) | 각 도구가 엔드포인트 하나입니다. SDK를 붙이면 의존성이 둘 늘고 인증 방식이 갈립니다 | provider API를 많이 쓰게 되면 SDK로 |
| 구현 중 발견 | 승인 타임아웃을 `Settings`로 뺐습니다 | **`ASGITransport`가 스트림을 통째로 버퍼링합니다** — 확인했습니다. 그래서 테스트가 SSE를 읽으면서 승인을 보낼 수 없고, 승인이 안 오는 경로를 300초 기다리게 됩니다 | 상수로 되돌리려면 테스트에서 private 속성을 찔러야 합니다 |
| 구현 중 발견 | `InProcessApprovalRegistry.pending`을 공개했습니다 | 같은 이유입니다. 테스트가 승인 보낼 시점을 알아낼 다른 방법이 없습니다. 운영 점검에도 씁니다 | 테스트가 SSE에서 실시간으로 읽을 수 있게 되면 뺍니다 |
| 구현 중 발견 | 통합 테스트의 가짜 모델·대역을 `tests/integration/conftest.py`로 옮겼습니다 | 테스트 파일끼리 import하면 mypy가 모듈을 못 찾습니다 (`__init__.py`가 없습니다) | `__init__.py`를 넣고 패키지로 만듭니다 |

## 구현 중 확인한 것

| 단정 | 실제 |
|---|---|
| 테스트가 SSE를 읽으면서 승인을 보낼 수 있다 | **못 합니다.** `ASGITransport`가 스트림을 통째로 버퍼링합니다 (0.6초에 세 이벤트가 한꺼번에) |
| `interrupt()`가 checkpointer 없이도 된다 | **안 됩니다.** 상태를 저장할 곳이 없어 `aget_state`가 터집니다. 그래서 checkpointer가 없으면 승인 확인을 건너뜁니다 |

## 리뷰에서 나온 것

자체 리뷰어 판정은 **반려**였습니다 (전문 `.superpowers/sdd/task-4-review.md`, 지적 8).
게이트 자체는 안 뚫린다고 확인해 줬고, 반려 사유는 다른 둘이었습니다.

| 게이트 | 제가 고른 것 | 왜 | 되돌리려면 |
|---|---|---|---|
| 리뷰 지적 처리 | **`stream_mode`를 `["messages", "updates"]` 둘로 켭니다** | 계약의 `tool_call_start`·`tool_call_result`를 발행할 곳이 `updates`밖에 없습니다. 텍스트는 `messages`에서만, 도구 사건은 `updates`에서만 가져와서 **APP-76이 걱정한 "같은 값이 두 경로로"가 생기지 않습니다** | 도구 이벤트를 포기하면 `messages` 하나로 돌아갑니다 |
| 리뷰 지적 처리 | 레지스트리 키를 `(chatId, approvalId)`로 | `approvalId`가 tool_call id라서 provider가 바뀌면 남의 대화 승인을 깨울 수 있습니다. 계약이 주는 `chatId`를 안 쓰고 있었습니다 | 전역 `approvalId`로 되돌립니다 |
| 리뷰 지적 처리 | `register()`를 `wait()`에서 분리해 **알리기 전에** 부릅니다 | 순서가 반대면 먼저 온 승인이 404를 받고, 스트림은 그걸 모른 채 300초를 기다린 뒤 거절로 끝냅니다 | 합칩니다. 레이스가 돌아옵니다 |
| 리뷰 지적 처리 | Linear·GitHub 토큰에 `Bearer`를 붙입니다 | **server가 raw access token을 줍니다** (heymoa-server `GetToolAccessTokenHandler` 실측: `tokenEncryptor.decrypt(...)` / refresh grant의 `accessToken`, 접두 없음). 둘 다 OAuth 토큰은 `Bearer`를 요구합니다. 안 붙이면 승인까지 받은 이슈 생성이 401입니다 | server가 형식을 바꾸면 여기도 바꿉니다 |

**남긴 것 하나**: `chatId` 락이 승인 대기 내내 잡힙니다. 공유 챗봇에서 다른 참석자가
최대 `approval_timeout_seconds` 동안 기다립니다. **락을 푸는 게 더 위험합니다** —
같은 checkpoint에 두 실행이 겹칩니다. 타임아웃을 짧게 두는 것으로 완화하고 `ponytail:`로 적었습니다.
