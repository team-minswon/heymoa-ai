# heymoa-ai

heymoa의 AI 서비스. FastAPI + LangGraph, **내부 전용** — heymoa-server만 호출한다.

1. `POST /internal/v1/analyses` — 전사 분석 (202 + callback)
2. `POST /internal/v1/agent-chats/{chatId}/messages` — agent 채팅 (SSE 스트리밍)

| | |
|---|---|
| 규약·명령어 | [CLAUDE.md](CLAUDE.md) |
| 우리가 구현할 계약 | [contracts/](contracts/README.md) |
| 레이어·툴체인·테스트 전략 | [설계 문서](docs/superpowers/specs/2026-07-21-heymoa-agent-foundation-design.md) |
| 개발 하네스 | [.harness/](.harness/README.md) |

아직 구현 전이다. 스캐폴드는 A1 이슈부터.
