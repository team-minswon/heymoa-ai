# Agent 실행 구조 — 구현 순서

## 구현에서 바뀐 것

착수 때 계획은 spec의 실행 모드 셋(DIRECT·FIXED_DAG·DYNAMIC)과 Read Skill 코드 검색 사다리였다. 2026-10-01~02
사용자 결정으로 멀티 에이전트, ReAct 루프, 도구 호출 기반 리트리버로 바꿨다. 실측에서 전사를 통째로 실은 턴이
「없다」고 답했고(거짓 부재), 여러 회의를 모으는 질문은 탐색 하나가 한 회의만 얕게 보고 끝났다. 결정과 되돌리는
조건은 [ADR](../../decisions/2026-10-01-chat-delegates-to-explorers.md), 그래프 위상은
[agent-graphs.md](../../design/agent-graphs.md)의 「채팅 그래프」가 갖는다.

```mermaid
flowchart LR
    subgraph 전["착수 때 계획"]
        A1["답 모델 첫 호출<br/>곧장 답하거나 계획 제출"] --> A2["코드가 계획 검증<br/>실행 모드 셋"]
        A2 --> A3["Read Skill<br/>코드 검색 사다리"]
        A3 --> A4["근거 봉투 합치기"]
        A4 --> A5["답 모델이 답"]
    end
    subgraph 후["구현한 구조"]
        B1["오케스트레이터<br/>지도만 받음"] --> B2["plan_write<br/>할 일 목록"]
        B2 --> B3["탐색 worker 병렬<br/>찾기 · 고르기 · 한 걸음 · 대조"]
        B1 --> B3
        B3 --> B4["근거 번호가 붙은 보고"]
        B4 --> B1
    end
    전 ~~~ 후
```

이어서 고친 자식 이슈는 [APP-829](https://linear.app/minswon/issue/APP-829)(계획 문장을 진행 줄로, 승인 버전 충돌 뒤
한 걸음 조회), [APP-830](https://linear.app/minswon/issue/APP-830)(범위 밖 출처 회의 제목),
[APP-834](https://linear.app/minswon/issue/APP-834)(지시문 예시를 실패 경로까지),
[APP-836](https://linear.app/minswon/issue/APP-836)(dev 착륙 전 보강)이다. 확정된 설계의 정본은 docs
`projects/PRO-48-명제-관계-온톨로지-재정립/spec/APP-605/spec.md`(브랜치 `docs/app-605/agent-lane-orchestration`)다.

아래는 착수 때의 계획입니다.

- 이슈: [APP-764](https://linear.app/minswon/issue/APP-764) — 부모 [APP-605](https://linear.app/minswon/issue/APP-605)
- spec: docs `docs/app-605/agent-lane-orchestration:projects/PRO-48-명제-관계-온톨로지-재정립/spec/APP-605/spec.md` @ `f3a2894`
- APP 브랜치: `feat/app-764/agent-execution` ← `feat/app-605/agent-lane`(dev `d2f2e993`)
- 병합: APP → `feat/app-605/agent-lane` squash(PR 없음, 검사 넷과 짝 검사 통과 뒤). APP-605 자식이 다 들어온 뒤 부모 → `dev` PR
- 검증: `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## 보조 문서

| 문서 | 무엇 |
|---|---|
| [`docs/research.md`](docs/research.md) | 외부 조사. 인용·귀속, LLM 판정자, 계획·실행 구조, 프롬프트 가이드. 끝에 "우리 계획에 대한 판정" 표 |
| [`docs/experiments.md`](docs/experiments.md) | 실험 E0~E10, 판정 규칙(결과 보기 전), 비용 추정, 통계, 구현 필요 I1~I7, 데이터셋 D1·D2 |
| [`docs/implementation.md`](docs/implementation.md) | G·S1·P·S2 를 코드와 file:line 으로 대조. LangGraph 소스 확인 |
| [`docs/prompts.md`](docs/prompts.md) | 프롬프트 개선안 O1~O4(오케스트레이터), J1~J5(판정), C1(인용 규칙). 지금 문장 → 바꿀 전문 |

## 목표에서 거꾸로

완료 기준은 넷이다 — 근거 없는 주장 수를 모드별로 남긴다 · 표식이 한 글자도 안 샌다 · 정책 값 하나로 현행으로 돌아간다 ·
권한 밖 노출·허위 인용·판 혼합을 개별 gate 로 보고한다. 조사가 이 순서를 정했다.

- 검증이 먼저다. 판정자는 실패 주입에 반응해야 하고(FBI 에서 판정자 5종이 평균 50% 넘게 놓침), 두 계열이 일치한 판정만 쓴다
- 인용은 문장 끝 `[N3]`(ALCE). 코드가 확정하는 것은 없는 번호·인용 없는 사실 문장뿐이고, 뒷받침 여부는 모델 판정(F1 약 80%)이라 그림자 관문으로 둔다
- 실행 모드·계획 DAG 는 네이티브 병렬 호출 대비 이득이 작다(LLMCompiler 지연 1.35배, 정확도 동률). 다단 읽기가 실측으로 흔할 때만 짠다
- 합성 11·26 케이스로는 가를 수 없다. 비교 실험의 하한이 100 이라(`benchmarks/settings.yml:15`) 합본과 보강이 필요하다

## 순서

```mermaid
flowchart LR
    A[A 선행 구현 · 무료] --> B[B 데이터셋 D1·D2]
    A --> C[C 제품 코드 G · S1 · P]
    B --> E1[E1 기준선 제품 3회차]
    E1 --> E23[E2·E3 판정자 검증 두 계열]
    E23 --> E4[E4 일치] --> E5[E5 기준선 채점]
    C --> E67[E6 G · E7 S1]
    E5 --> E67 --> E8[E8 G+S1 지금 1등] --> E9[E9 P] --> E10[E10 M → S2 판단]
```

A·B·C 는 과금이 없고 서로 기다리지 않는다. E 는 차례대로이고 과금 회차는 돌리기 전에 비용을 묻는다.
판정 프롬프트와 오케스트레이터 프롬프트는 외부 자료 확인 → 초안 → Codex 피어 리뷰 → 한국어 윤문 → 사용자 확정을 밟는다.

### A. 선행 구현 (평가 도구, 무료)

| id | 무엇 | 자리 |
|---|---|---|
| V1 | 루브릭 분리 — 끝남 `9acf2c5c` | `benchmarks/grading/rubrics/chat-turn.yaml` |
| V1b | 루브릭 보완: J1 등급 경계(3 과 1), J2 gate 해당 없음 구분과 `outside_scope_undisclosed` 를 출처 미표시로 좁히기, J3 후보 판정 문장을 루브릭 플래그로, J4 판정 입력에 앞 답 싣고 도구를 산출에서 떼기 | `docs/prompts.md` J1~J4 |
| I1 | 채점·판정자 검증 경로에 Codex 판정자(구조화 출력 대역 포함) | `benchmarks/grading/run.py:77`·`:248`·`:254`, `verification/run.py:83` |
| I2 | 주입 반응을 gate 뒤집힘으로도 판정 | `verification/reaction.py:135` |
| I3 | 채팅 주입: 출처 안 밝힌 범위 밖 노트, 판 혼합, 음성 대조, G 뒤 인용 번호 밀기 | `verification/injections.py:250` |
| I4 | 집계: 케이스별 부호 검정, 턴 McNemar, 두 계열 κ, 왕복·거절·서버 조회 | 새 `benchmarks/report/comparison/paired.py` |
| I5 | 구조 변경 `Variable`(`structure`) | `experiment/definition.py:70`, `report/comparison/alignment.py:19` |
| I6 | 턴 기록에 표식 있는 전문과 관문 결과(G 와 같이) | `benchmarks/chat/run.py:237` |
| J5 | 주장 판정 `label.md` 채팅 문장과 근거 조각을 번호표 단위로 | `docs/prompts.md` J5 |

### B. 데이터셋

- D1 합본: 채팅 데이터셋 여섯(129 케이스, 143 턴)을 한 카드로 묶는다
- D2 합성 보강 48건: 섞인 호출 · 곧장 답할 턴 · 한 응답 여러 읽기 · 노트 판 혼합 · 번호를 헷갈리기 쉬운 근거. 실제 회의 본문 금지

### C. 제품 코드 (구현 순서 `S1c ∥ S1b ∥ (S1a → G → S1d)` → P)

- **G 인용 표식·그림자 관문**: `citation_marks.py`(infrastructure), `application/services/chat_citations.py`, `stream/events.py` 걷어내기, `session.py` 관문, 계측. 표식 규칙 한 줄을 `chat/scoped` 에 같이 넣는다. 되돌리기는 커밋 하나
- **S1a 턴 맥락 한 번 조립**: `AgentContext.sections`. 승인 지식 HTTP 와 보정 리트리버 반복이 사라진다
- **S1b 섞인 호출**: `direct_tools` 래퍼가 읽기는 실행하고 핸드오프에 error 로 답한다. ADR `2026-08-06-parallel-direct-tool-calls.md` 갱신
- **S1c 낱말 겹침 판정 삭제**: 삭제 범위는 `docs/implementation.md`. **제품 동작이 바뀌므로 E7 에서 따로 잰다**
- **S1d 세션 예외 경계**: except 셋을 하나로, `isinstance(AIMessage)` 두 자리 삭제
- **P 프롬프트**: O1 `chat/refusal`(S1b 뒤), O2 `chat/scoped`(G 뒤), O3 `chat/duplicate`, O4 `chat/rejection` → `providers/rejection`
- 되돌리기: 커밋마다 revert. S2 를 짜면 정책 `execution` 기본 `legacy`

### E. 실험

`docs/experiments.md` 5절이 정본이다. 판정 규칙은 결과를 보기 전에 거기 적었다.
제품은 luna 게이트웨이(케이스당 실비 약 0.0007 달러, 실측), 판정은 Codex sol(구독)과 gemini-2.5-flash(게이트웨이) 두 계열이 일치한 단위만 쓴다.
재생 모드는 분산을 못 재므로 회차는 녹음 모드로 카세트 폴더를 따로 둔다. 첫 글자 지연은 벤치마크로 못 재므로 짝 검사와 운영 지표로 본다.

### E10 뒤. S2 판단

`docs/experiments.md` 6절의 발동 조건을 넘은 후보만 짠다. 옛 checkpoint 재개 함정(없는 노드 태스크가 조용히 버려짐)은 `docs/implementation.md` S2 절.

## 마지막 관문

검사 넷, 그다음 `uv run pytest -m "pair and not eval"`. S2 에서 `execution` 을 도입했으면 `legacy`·`modes` 두 상태로.
`heymoa-app:local` 이미지가 없어 안 돌면 통과로 세지 않는다.

## 안 하는 것

- 명제 · 관계 lane: APP-605 의 다음 자식. 실시간 관계 스위치는 꺼져 있다(APP-606 대기)
- 앞단 복잡도 라우터: Adaptive-RAG 분류기 정확도 54.5%, 오케스트레이터가 이미 그 결정을 한다
- 한국어 검색 방식 비교, typed Anchor 와 범위 세 축, Web lane, 다층 cache, 외부 반출 Guardrail, 전역 lane: APP-605 의 뒤 자식
- 인용 관문을 막는 쪽으로 바꾸기: 그림자 수치를 본 뒤 정한다
- 쓰기 위임 구조(provider 서브그래프 · 승인 게이트) 변경
- 채팅 턴 잠금: APP-766 이 끝냈다

---

<!--
규약
- 날짜를 쓰지 않는다. 순서는 이슈 번호가, 시점은 git 과 Linear 가 안다.
- 상태·진행률을 쓰지 않는다.
- 설계 근거를 다시 쓰지 않는다. spec 을 가리킨다.
- 이 파일은 작업 레포의 docs/issues/APP-nnn-<slug>/plan.md 에 저장한다.
- 보조 문서는 같은 이슈 폴더의 docs/ 아래에만 저장한다.
-->
