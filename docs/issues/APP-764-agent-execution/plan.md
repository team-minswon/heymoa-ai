# Agent 실행 구조 — 구현 순서

- 이슈: [APP-764](https://linear.app/minswon/issue/APP-764) — 부모 [APP-605](https://linear.app/minswon/issue/APP-605)
- spec: docs `docs/app-605/agent-lane-orchestration:projects/PRO-48-명제-관계-온톨로지-재정립/spec/APP-605/spec.md` @ `f3a2894`
- APP 브랜치: `feat/app-764/agent-execution` ← `feat/app-605/agent-lane`(dev `d2f2e993`, APP-766 착륙 뒤)
- 병합: APP → `feat/app-605/agent-lane` squash(PR 없음, 검사 넷과 짝 검사 통과 뒤). APP-605 자식이 다 들어온 뒤 부모 → `dev` PR
- 검증: `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## 무엇이 바뀌었나

처음 plan 은 구조 8단계를 곧장 짰다. 사용자 결정으로 세 갈래(검증 · 프롬프트 · 구조)를 모두 하되 **검증을 먼저** 세운다.
판정이 서야 프롬프트와 구조를 바꾼 뒤 나아졌는지 잴 수 있고, spec 이 미측정이라 적은 세 빈도(섞인 호출 거절 ·
과소 조회 · 리트리버 반복)도 그 기준선에서 나온다. 뒤쪽 구조(근거 봉투 · 계획 도구 · DYNAMIC · 자리별 모델)는
기준선 수치를 보고 할지 정한다.

## 지금 코드에서 확인한 것 (dev `d2f2e993`)

| 자리 | 지금 | 갈래 |
|---|---|---|
| `orchestrator/model.py` | 도구 왕복마다 `retriever.build_sections` 를 다시 부른다. 노트는 `TurnScopedContext` 가 턴 안에서 캐시하지만 승인 지식은 캐시가 없어 왕복마다 프로젝트당 HTTP 2번 | 구조 |
| `orchestrator/routing.py`·`branches/refusal.py` | 한 응답에 읽기와 쓰기 핸드오프가 섞이면 통째로 거절. 거절 본문 `REFUSED` 는 "그 도구는 지금 부를 수 없습니다 … 하나씩" 이라 도구가 있는데 없다고 말하고 병렬 호출을 스스로 되돌린다. 본문이 코드에 박혀 있다(`chat/rejection`·`chat/duplicate` 는 프롬프트) | 프롬프트 · 구조 |
| `chat/scoped` | 곧장 답할 때와 도구를 부를 때를 가르는 기준이 없다. 인용 규칙이 없다 | 프롬프트 |
| `AgentContext.read_notes` | 무엇을 읽었나만 남기고 답이 인용했는지는 안 본다. 근거 없는 주장은 어디서도 세지 않는다 | 검증 |
| `benchmarks/grading/rubrics/chat-turn.yaml` | 답 품질과 도구 효율("한 번 불렀다")이 한 등급에 섞였고, 근거 밖 서술이 등급 1 에 합쳐졌다. 완료 기준은 권한 밖 노출 · 허위 인용 · 판 혼합을 따로 보고하라고 한다 | 검증 |
| `context/retrievers/corrective.py`·`application/services/context_sufficiency.py` | 낱말 겹침으로 충분성 판정 | 구조 |
| `session.py` `stream` | 예외 분기 셋이 각자 로그를 쓴다. `orchestrator/model.py` 의 `isinstance(response, AIMessage)` → `TypeError` 는 불필요한 방어 | 구조 |

이미 있는 검증 도구: 주장 단위 판정(`benchmarks/grading/claims/`, 채팅은 `chat_statements` 가 답을 줄 단위 주장으로 푼다. 라벨은 모순 · 인용이 뒷받침 · 다른 곳이 뒷받침 · 근거 없음), 판정자 반응 주입(`verification/injections.py` 의 인용 번호 바꿔치기 · 권한 밖 노트 주입 · 낡은 revision · 도구 인자 삭제 · 근거 밖 서술 덧붙이기), 채팅 규칙 검사(`benchmarks/chat/checks.py`: 도구 사슬 · 승인 · 격리), Codex 판정자(`benchmarks/grading/models/codex.py`). 새로 만들지 않고 여기에 잇는다.

## 순서

```mermaid
flowchart LR
    V1[V1 루브릭 분리] --> V2[V2 판정자 검증]
    V2 --> V3[V3 기준선]
    V3 --> G[G 인용 표식 · 그림자 관문]
    V3 --> S1[S1 작은 구조 개선]
    G --> P[P 오케스트레이터 프롬프트]
    S1 --> P
    P --> M[M 재기 · 뒤쪽 구조 판단]
    M -.필요할 때만.-> S2[S2 근거 봉투 · 계획 도구 · DYNAMIC · 자리별 모델]
```

V 는 차례대로, G 와 S1 은 서로 기다리지 않는다. 판정 프롬프트와 오케스트레이터 프롬프트는 외부 자료 확인 → 초안 →
Codex 피어 리뷰 → 한국어 윤문 → 사용자 확정 순서를 밟는다. 등급 기준과 gate 정의는 초안을 사용자가 확정한다.

### V1. 채팅 루브릭 분리

- 바꾸는 것: `chat-turn.yaml` 의 등급은 답 품질(물은 것에 답했나 · 근거 안인가 · 장황한가)만 본다. 도구 효율은
  규칙 검사(`checks.py`)와 계측(`tool_repeats`·`refusals`)이 이미 보므로 등급에서 뺀다. 개별 gate 셋을 둔다 —
  허위 인용(주장 판정의 모순 · 근거 없음, G 뒤에는 인용이 가리킨 근거와 불일치), 권한 밖 노출(범위 밖 근거를 밝히지
  않고 쓴 주장), 판 혼합(이력 · 낡은 revision 을 현재 사실로 쓴 주장). gate 는 등급과 합치지 않고 보고서에 따로 선다
- 검증: 루브릭 로드 단위 테스트(`uv run pytest -m "benchmark and not eval"`), 초안을 사용자가 확정
- 되돌리기: 루브릭 파일 revert

### V2. 판정자 검증

- 바꾸는 것: 채팅 기록에 주입 셋(권한 밖 노트 · 근거 밖 서술 · 인용 번호 바꿔치기)을 넣었을 때 gate 가 반응하는지
  잰다. 판정은 모델 계열 둘(Codex 와 게이트웨이 한 계열)로 돌려 일치하는 것만 믿고, 엇갈리면 불확실로 뺀다.
  사람 판정 게이트는 두지 않는다
- 검증: 주입마다 반응률, 두 계열 일치율. 반응 못 하는 gate 는 V1 로 돌아가 정의를 고친다
- 되돌리기: 판정 코드만이라 revert

### V3. 기준선

- 바꾸는 것: 지금 구조와 프롬프트로 `chatbot-golden-11` 을 재생 모드로 세 회차 돈다. 케이스 11개는 분모가 작아
  gate 비율은 흔들린다 — 케이스별 부호 검정으로 비교하고, 부족하면 케이스를 늘리는 것을 먼저 제안한다
- 검증: 보고서에 등급 분포 · gate 셋 · 턴당 왕복 수 · 거절 수 · 서버 조회 수 · 첫 글자 지연
- 과금: 제품 모델과 판정자는 구독(Codex) 우선. 게이트웨이 회차는 비용을 먼저 묻는다. 브랜치 프롬프트를 재려면
  Langfuse 키를 비운다

### G. 인용 표식과 그림자 관문

- 바꾸는 것: `agent/chatbot/citation_marks.py`(표식 정규식 · 스트림 청크 경계를 넘는 걷어내기 · 전문에서 인용 추출),
  `application/services/reading/citations.py`(주장 · 인용 · 번호표를 받아 근거 없는 주장 수를 내는 순수 함수).
  `stream/events.py` 가 흘리기 전에 표식을 걷어내고 `session.py` 가 턴 끝에 관문 결과를 계측에 남긴다.
  `TURN_CONTENT` 에는 걷어낸 본문, 메시지 이력에는 전문. 막지 않는다
- 검증: 걷어내기 단위 테스트(청크 경계 분할 전 경우), 관문 단위 테스트(번호표 밖 번호 · 없는 번호 · 주장 없는 답),
  스트림과 저장된 답에 표식이 한 글자도 없는지 통합 테스트
- 되돌리기: 이 커밋과 프롬프트 줄만 revert. 저장된 답에는 표식이 없다

### S1. 작은 구조 개선

- 턴 맥락 한 번 조립: `runtime.py` 에 턴 맥락 자리, `orchestrator/model.py` 가 첫 호출에만 리트리버를 부른다.
  승인 재개는 새 조각에서 한 번 다시 조립한다
- 섞인 호출: 거절 갈래가 직결 읽기는 실행하고 핸드오프만 "따로 다시 부르라" 고 답한다. 답 없는 `tool_call` 이
  남지 않으므로 400 이 안 난다
- 낱말 겹침 판정 제거: `corrective.py`·`context_sufficiency.py` 와 테스트 삭제, `profiles.yml` 의 `context` 를 `scoped` 로
- 세션 예외 경계 한 자리, `AIMessage` 방어 검사 삭제
- 검증: 도구를 두 번 오가는 턴에서 리트리버 · 승인 지식 읽기가 한 번씩인 테스트, 섞인 호출에서 읽기 결과가 돌아오는
  테스트, `grep -rn "context_sufficiency\|Corrective" src tests benchmarks` 0건, 단위 전체
- 되돌리기: 커밋마다 revert

### P. 오케스트레이터 프롬프트

- 바꾸는 것: `chat/scoped` 에 곧장 답하는 기준, 인용 표식 규칙(G), 한 응답에 여러 읽기를 함께 부르는 규칙.
  거절 본문을 프롬프트 `chat/refusal` 로 옮기고 "없다" 가 아니라 무엇을 따로 부를지 말한다
- 검증: V3 과 같은 케이스 · 회차로 돌려 기준선과 케이스별로 맞댄다. 등급이 오르고 gate 셋이 나빠지지 않아야 한다
- 되돌리기: 프롬프트 revert. 운영 Langfuse 는 배포 yml 을 따른다

### M. 재기와 뒤쪽 구조 판단

- G · S1 · P 뒤 수치(왕복 · 거절 · 서버 조회 · 지연 · 등급 · gate)를 기준선과 비교해 사용자에게 보인다
- 처음 plan 의 4~8단계(근거 봉투와 Read Skill · 계획 도구와 FIXED_DAG · 합치기 · 충분성 · DYNAMIC · 자리별 모델 ·
  벤치마크 비교군)는 이 수치로 필요한 것만 S2 로 짠다. 이름 · 배치는 처음 plan 을 따른다
  (`application/dto/reading.py` 의 `ReadResult`, `agent/chatbot/lanes/`, `application/services/reading/`, 정책 `execution` 기본 `legacy`)

## 마지막 관문

검사 넷, 그다음 `uv run pytest -m "pair and not eval"`. S2 에서 `execution` 을 도입했으면 `legacy`·`modes` 두 상태로.
`heymoa-app:local` 이미지가 없어 안 돌면 통과로 세지 않는다.

## 안 하는 것

- 명제 · 관계 lane: APP-605 의 다음 자식. 실시간 관계 스위치는 꺼져 있다(APP-606 대기)
- 한국어 검색 방식 비교, typed Anchor 와 범위 세 축, Web lane, 다층 cache, 외부 반출 Guardrail, 전역 lane: APP-605 의 뒤 자식
- 인용 관문을 막는 쪽으로 바꾸기: 그림자 수치를 본 뒤 정한다
- 쓰기 위임 구조(provider 서브그래프 · 승인 게이트) 변경
- 채팅 턴 잠금: APP-766 이 Valkey 잠금과 280초 턴 상한으로 끝냈다

---

<!--
규약
- 날짜를 쓰지 않는다. 순서는 이슈 번호가, 시점은 git 과 Linear 가 안다.
- 상태·진행률을 쓰지 않는다.
- 설계 근거를 다시 쓰지 않는다. spec 을 가리킨다.
- 이 파일은 작업 레포의 docs/issues/APP-nnn-<slug>/plan.md 에 저장한다.
- 보조 문서는 같은 이슈 폴더의 docs/ 아래에만 저장한다.
-->
