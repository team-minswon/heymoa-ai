# 나중에 도입할 것

agent serving에 필요하지만 지금 만들면 안 되는 것들. 각 항목의 **트리거**는
"무엇이 생기면 이걸 만들 때가 되는가"다. 트리거 전에 만들면 상상으로 만들게 된다.

## 하네스

| 무엇 | 수단 | 트리거 | 왜 지금은 아닌가 |
|---|---|---|---|
| 비결정적 테스트 전략 | skill (superpowers `test-driven-development`를 같은 이름으로 덮어씀) | 첫 LLM 호출 코드 | LLM 출력은 같은 입력에 다른 답을 준다. RED→GREEN이 성립 안 하는데, 대안을 정하려면 실제로 한 번 막혀봐야 한다 |
| LangGraph 상태 규율 | skill | 첫 그래프 노드 | 무엇을 state에 두고 무엇을 `context=`로 흘릴지는 노드가 있어야 판단된다 |
| 계약 준수 검증 | agent | 첫 엔드포인트 구현 | 검증할 응답이 없다 |
| LLM-as-judge | skill + CI 잡 | 규칙으로 못 잡는 품질 문제가 실제로 나올 때 | 지금은 형식·환각만 규칙으로 잡는다. "요약이 좋은가"는 judge가 필요하다 |
| 토큰 비용 델타 | hook 또는 CI 잡 | 평가 잡이 돌기 시작할 때 | 비용이 0이다 |

프로젝트 skill이 플러그인 skill을 이긴다(Enterprise > Personal > Project > Plugin).
superpowers의 스킬이 이 도메인에 안 맞으면 같은 이름으로 덮어쓴다.

## 인프라·구현

| 무엇 | 트리거 | 왜 지금은 아닌가 |
|---|---|---|
| 별도 워커(arq) — 잡 유실 방지 | 분석 유실이 관측되거나 분석 시간이 배포 주기보다 길어질 때 | 재시도·워치독이 heymoa-server 소유다. 지금 넣으면 기능 중복 |
| Bedrock 어댑터 | Bedrock으로 갈 때 | 경계(`CachedPrompt` + 어댑터 Protocol)는 이미 그어뒀다. 붙이는 건 구현 하나 |
| 로그 마스킹 | `toolCredentials`가 들어오는 채팅 기능 | 마스킹할 비밀이 아직 없다 |
| 토큰 사용량·소요 시간 로그 | 실제 전사로 한 번 돌려본 뒤 | 무엇을 재야 하는지는 돌려봐야 안다 |
| 전사 길이 상한 | 컨텍스트 초과가 실제로 나거나 실제 전사 길이를 측정한 뒤 | 지금 정하면 추측 숫자가 된다. 3시간 회의가 몇 토큰인지 본 적이 없다 |
| graceful shutdown 검증 | 첫 배포 | 코드가 아니라 운영 환경에서 확인할 문제다. `stop()`은 `join()`을 하지만 uvicorn이 SIGTERM에서 lifespan을 제대로 부르는지는 미확인 |

근거는 [분석 실행 엔진 ADR](decisions/2026-07-22-analysis-execution-engine.md).

## 문서

| 무엇 | 어디 | 트리거 |
|---|---|---|
| architecture · sequence diagram | `docs/design/` | 그래프 구조가 정해질 때 |
| ERD | `docs/design/` | checkpointer 외 테이블이 생길 때 |
| PRD · userflow | `docs/design/` | 제품 요구가 이슈보다 커질 때 |
| LangGraph 상태 정의 · 최적화 | `docs/llmops/` | 첫 그래프 노드 |
| 평가 전략 · 골든셋 관리 | `docs/llmops/` | 프롬프트가 코드에 박히는 순간 |
| 토큰 비용 모니터링 | `docs/llmops/` | 평가 잡이 돌기 시작할 때 |

## 코드

| 무엇 | 트리거 |
|---|---|
| `tests/eval/`의 전사를 실제 회의로 교체 | 실제 전사를 한 번이라도 확보하면. 지금 케이스는 손으로 쓴 것이라 짧고 깨끗하다 |
| CI의 eval 잡 | 프롬프트를 자주 고치게 될 때. 매 PR에 돌리면 돈이 든다 |
