# heymoa-ai

heymoa의 AI 서비스. FastAPI + LangGraph, **내부 전용** — heymoa-server만 호출한다.

1. `POST /internal/v1/analyses` — 전사 분석 (202 + callback)
2. `POST /internal/v1/agent-chats/{chatId}/messages` — agent 채팅 (SSE 스트리밍)

| | |
|---|---|
| 규약·명령어 | [CLAUDE.md](CLAUDE.md) |
| 우리가 구현할 계약 | [../docs/contracts/](../docs/contracts/README.md) |
| 구조·흐름·ERD | [docs/design/](docs/design/architecture.md) |
| 나중에 도입할 것 | [docs/roadmap.md](docs/roadmap.md) |
| 결정 이력 | [docs/decisions/](docs/decisions/) |
| 개발 하네스 | [harness/v001-2026-07-22/](harness/v001-2026-07-22/README.md) |

아직 구현 전이다. 스캐폴드는 A1 이슈부터.
