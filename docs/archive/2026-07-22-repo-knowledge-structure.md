# 레포 지식 구조 재설계

**상태**: 승인됨 · 2026-07-22

## 왜 다시 짜는가

스캐폴드 단계인데 하네스부터 만들어버렸다. 세션 기록 훅, 계약 미러, 역할 에이전트 3종,
`.harness/` 운영 문서 — 전부 "무엇이 필요한지 알기 전에" 도입한 것들이다.
결과는 폴더가 지저분해지고 매 작업마다 병목이 하나씩 늘어난 것이었다.

지금 정할 것은 하네스가 아니라 **하네스가 앉을 지식 구조**다.

## 1. 디렉터리 구조

```
heymoa-agent/
├── CLAUDE.md                  # 에이전트 진입점. 구속력 있는 규칙 + 지도
├── README.md                  # 사람 진입점
├── harness/
│   └── v001-2026-07-22/
│       ├── README.md          # 이 버전이 무엇을 하고 왜 생겼나
│       ├── agents/
│       ├── skills/
│       └── hooks/
├── .claude/
│   ├── skills  -> ../harness/v001-2026-07-22/skills
│   └── settings.json          # agents 심링크는 첫 agent가 생길 때
└── docs/
    ├── roadmap.md             # 추후 도입 항목 + 각각의 트리거
    ├── decisions/             # ADR
    ├── design/                # architecture · ERD · userflow · sequence · PRD
    ├── llmops/                # LangGraph 상태 정의 · 평가/회귀 · 토큰 비용
    └── superpowers/{specs,plans}/
```

`design/`과 `llmops/`를 나눈 이유 — 전자는 서비스가 무엇을 하는가고 후자는 agent가 어떻게
동작하는가다. 일반 백엔드에 없는 층이라 섞이면 둘 다 안 읽힌다.

## 2. 지식의 경계

**API 공통 스펙의 원본은 `../docs/contracts/` 하나뿐이다.** 이 레포로 복사하지 않는다.
사본은 언제나 원본보다 낡고, 두 곳이 있으면 어느 쪽이 맞는지 매번 확인해야 한다.

그 외 이 서비스 안의 결정(레이어·테스트·LangGraph 상태·평가 전략)은 전부 여기 있다.
코드와 같은 PR에서 같이 바뀌어야 하기 때문이다.

## 3. 하네스 버전 관리

### 원본은 `harness/v00N-<날짜>/`, `.claude/`는 포인터

hook과 agent·skill은 다르게 동작한다.

| 종류 | 경로 제약 | 연결 방식 | 검증 |
|---|---|---|---|
| hook | 없음 — `${CLAUDE_PROJECT_DIR}`로 레포 어디든 가리킨다 | 경로 직접 지정 | ✅ 문서 확인 |
| skill | `.claude/skills/<name>/SKILL.md` 고정 | 심링크 | ✅ 문서가 심링크 지원 명시 |
| agent | `.claude/agents/` 고정 | 심링크 | ⬜ 문서에 없음 — 첫 agent 만들 때 `claude --debug`로 확인 |

**프로젝트 skill이 플러그인 skill을 이긴다** (Enterprise > Personal > Project > Plugin).
superpowers의 스킬이 이 도메인에 안 맞을 때 같은 이름으로 덮어쓸 수 있다는 뜻이다.

`.claude/rules/`도 심링크를 지원한다. 규칙이 늘어나 CLAUDE.md가 비대해지면 쓸 카드다.

hook을 붙이게 되면 이렇게 쓴다 (v001에는 아직 hook이 없다).

```json
"command": "python3 \"$CLAUDE_PROJECT_DIR/harness/v001-2026-07-22/hooks/token_cost.py\""
```

```bash
ln -sfn ../harness/v001-2026-07-22/skills .claude/skills
```

전환과 롤백이 심링크 두 줄이 된다. 심링크는 사본이 아니라 포인터라 드리프트가 없다.

agent 심링크만 미확인이지만 지금 막히지 않는다 — v001은 agents가 비어서 시작하므로 걸 심링크가 없다.
안 따라가는 것으로 밝혀지면 복사 스크립트가 대안인데, 그건 사본이라 드리프트가 생긴다.

### 이름은 `harness/`, 점을 붙이지 않는다

`.harness/`는 [Harness.io](https://developer.harness.io/docs/platform/git-experience/configure-git-experience-for-harness-entities/)가
파이프라인 YAML을 두는 디렉터리 규약이다. 이름이 겹치면 나중에 헷갈린다.
숨길 이유도 없다 — 설정 찌꺼기가 아니라 실물이다.

### 버전은 마일스톤마다 자른다

`v001` = 스캐폴드 단계. 다음 후보는 첫 그래프, 평가 도입, 배포.
오타나 문구 수정은 현재 버전 안에서 그대로 고친다 — git이 이미 추적한다.

### v001은 비어서 시작한다

`agents/`·`skills/`·`hooks/` 전부 빈 채로 둔다.

기존 planner·implementer·verifier 3종은 superpowers의 SDD가 주는 역할과 겹쳤다.
겹치는 걸 다시 정의하면 어느 쪽이 이기는지 알 수 없다. 진짜로 부족한 게 무엇인지는
첫 그래프를 짜봐야 나온다.

hook도 0개다. hook이 맞는 건 "매번 자동으로 일어나야 하고 에이전트가 까먹으면 안 되는 것"인데,
지금 그런 건 CI가 전부 커버한다.

## 4. 기록 — 기능으로 가른다

에이전트한테 실제로 구속력이 있는 건 두 가지뿐이다. 매 세션 로드되는 것(`CLAUDE.md`)과
기계가 막는 것(CI·lint·hook). `docs/` 아래 문서는 둘 다 아니라서 읽힐 수도 안 읽힐 수도 있다.

`.harness/CHANGELOG.md`가 실패한 이유가 그거다. 다 적혀 있었지만 아무것도 막지 못했다.

| 성격 | 어디 | 왜 |
|---|---|---|
| 지켜야 하는 규칙 | `CLAUDE.md` 한 줄 + 근거 링크 | 여기 없으면 안 읽힌다 |
| 기계로 막을 수 있는 규칙 | CI · lint · hook | 문장보다 강하다. 가능하면 여기로 승격 |
| 근거 · 맥락 · 기각한 대안 | `docs/decisions/*.md` | grep 대상. 규칙이 왜 있는지 물을 때 열린다 |

### ADR 형식

```yaml
---
date: 2026-07-22
scope: harness          # harness | service
status: active          # active | superseded | reverted
supersedes: 2026-07-21-session-log-hook.md
---
# 제목

**맥락** — 무엇이 문제였나
**결정** — 무엇을 했나
**기각한 대안** — 왜 다른 길로 안 갔나
**되돌리는 조건** — 무엇이 바뀌면 이 결정이 틀려지나
```

`status: reverted`가 이번 세션의 실패를 정확히 막는다. 훅을 넣었다 뺐는데 "뺐다"는 사실이
검색 가능한 형태로 없어서, 다음 에이전트가 같은 훅을 다시 제안할 수 있었다.

**되돌리는 조건**이 나머지 셋보다 중요하다. 맥락·결정·대안은 대개 적히는데
"언제 이 결정을 뒤집어야 하나"가 안 적혀서 결정이 영구 규칙처럼 굳는다.

### 목록 파일은 만들지 않는다

에이전트는 목차를 훑지 않고 glob·grep으로 찾는다. `ls docs/decisions/`가 목록이고
`grep -l "status: active"`가 필터다. 손으로 갱신하는 색인은 반드시 썩는다.

### CHANGELOG를 다시 만들지 않는 이유

하네스는 배포되는 물건이 아니라 결정의 누적이다. 릴리스가 없는 것에 릴리스 형식(Keep a Changelog)을
씌운 게 `.harness/CHANGELOG.md`가 어색했던 이유다. ADR이 형식상 맞다.

## 5. CLAUDE.md에 남길 규칙

구속력이 필요한 것만 남기고 나머지는 링크한다.

1. 의존은 안쪽으로만 — `lint-imports`가 강제
2. API 공통 스펙의 원본은 `../docs/contracts/`. 여기 복사하지 않는다
3. `toolCredentials`는 LangGraph `context=`로만 흐른다
4. main에서 직접 구현하지 않는다 (이슈 1 = worktree 1 = PR 1)
5. 한국어는 문서·커밋·PR 전부 평어로 쓴다

## 6. roadmap.md — 나중에 도입할 것과 트리거

agent serving에 필요하지만 지금 만들면 안 되는 것들이다. 각 항목에 **무엇이 없어서
아직 안 만드나**를 적어서, 나중에 읽는 사람이 도입 시점을 스스로 판단할 수 있게 한다.

| 무엇 | 수단 | 트리거 |
|---|---|---|
| LangGraph 상태 규율 — checkpoint 유출 검사 | skill | 첫 그래프 노드 |
| 계약 준수 — SSE 이벤트 6종, 응답 스키마 | subagent | 첫 엔드포인트 구현 |
| 골든셋 회귀 · LLM-as-judge | skill + CI 잡 | 프롬프트가 코드에 박히는 순간 |
| 토큰 비용 델타 | hook 또는 CI 잡 | 평가 잡이 돌기 시작할 때 |

## 7. 실행 순서

1. `harness/v001-2026-07-22/` 생성 + `.claude/skills` 심링크 + `settings.json` 정리
3. `docs/` 재편 — `design/`·`llmops/`·`decisions/` 생성, 2026-07-21자 spec 2개 삭제,
   `roadmap.md` 작성
4. `CLAUDE.md`·`README.md` 새로 작성
5. `docs/decisions/` 첫 장들 — 이번 재설계(active), 그리고 되돌린 것들(세션 훅 · 계약 미러 ·
   `.harness/` · 역할 에이전트 3종)을 `status: reverted`로

5번이 이번 사이클의 실질 산출물이다. 지운 것들이 왜 지워졌는지가 남아야 다음에 같은 걸 안 만든다.

## 기각한 대안

- **`.claude/`를 원본으로 두고 git tag로 버전 관리** — 롤백은 되지만 "지금 무슨 버전인가"가
  디렉터리에 안 보인다. 마일스톤 단위 스냅샷이 목적이라 눈에 보이는 쪽을 택했다
- **버전 폴더를 `.claude/`로 복사하는 스크립트** — 사본이라 드리프트가 생긴다. 심링크가 안 될 때만
- **하네스 전용 CHANGELOG 분리** — 서비스 결정과 하네스 결정을 시간순으로 같이 읽는 게 낫다.
  frontmatter의 `scope`로 구분되므로 grep으로 갈라진다
