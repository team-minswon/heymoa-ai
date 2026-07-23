# creating-issues skill — 이슈를 만드는 절차

작업 중 후속·블로커를 발견했을 때 이슈를 **일관되게 만드는** 절차를 정의합니다.
`writing-issues`(내용 형식)·`working-an-issue`(이슈를 받아 끝내는 흐름)와 겹치지 않게,
이 skill은 **만들고 연결하는 절차**만 갖습니다.

## 왜

`writing-issues` 규칙은 이슈 **내용**(네 덩어리, 짧게)만 정합니다. 이슈를 **만드는 절차**는
정의가 없어, 지난 세션에서 즉흥으로 만들었습니다(APP-138·139·140·141). 필드·연결·상태를
일관되게 채우는 절차가 필요합니다.

## 범위

**반응형만입니다.** 작업 중 후속 작업이나 블로커를 발견했을 때 이슈를 만드는 흐름 하나만
다룹니다. 미리 여러 개를 배치로 만드는 계획형은 범위 밖입니다.

## 산출물 두 개

| 무엇 | 어디 | 역할 |
|---|---|---|
| 트리거 | `issue-tracking.md`의 ④·⑤ 옆 한두 줄 | 항상 로드 — "후속·블로커를 발견하면 그 자리에서 creating-issues로 만든다" |
| 절차 | `harness/v002-2026-07-23/skills/creating-issues/SKILL.md` + `.claude/skills` 심링크 | 이슈를 만드는 절차: 필드·연결·상태 판단 |

트리거를 `issue-tracking`에 두는 이유: 그 규칙이 "이슈 생애의 어느 순간에 무엇을 하나"를
갖고, 후속·블로커는 작업 중 어느 순간(설계·구현·④·⑤)에도 나올 수 있어 그 rule이 자연스러운
자리입니다. `writing-issues`는 "내용을 어떻게 쓰나"라 workflow 트리거를 섞으면 초점이
흐려집니다. 새 always-loaded 파일을 만들지 않아 매 세션 컨텍스트를 더 먹지 않습니다.

트리거를 특정 순간(④·⑤)으로 좁히지 않습니다 — 좁히면 설계 변경·일반 구현 중 발견을 놓칩니다.

## 경계 — 세 조각이 안 겹치게

```mermaid
flowchart LR
    발견["작업 중 후속·블로커 발견"] -->|트리거 · issue-tracking rule| C["creating-issues (skill)<br/>절차: 필드·연결·상태"]
    C -->|내용 형식은| W["writing-issues (rule)<br/>네 덩어리 · 짧게"]
    C -->|만든 이슈를 나중에| WI["working-an-issue (skill)<br/>받아서 끝냄 + spec 작성"]
```

## skill이 정하는 것 (절차만, 내용은 링크)

- **언제 만드나**: 되돌리기 어렵거나 지금 흐름을 끊는 후속·블로커입니다. 사소한 것은 그 자리에서
  처리하고 이슈로 만들지 않습니다(YAGNI).
- **필드**: team=App · label=`heymoa-ai` · assignee는 비우지 않습니다(기본 자기 자신,
  issue-tracking 근거). 제목은 명사형입니다(기존 규칙 링크, 재서술하지 않습니다).
- **status 판단**: 지금 착수할 수 있으면 **Todo**, 선행 조건이 안 풀렸으면 **Backlog**입니다
  (CLAUDE.md 기준 그대로).
- **연결**: 큰 작업의 하위면 `parent`, 단순 참조면 `related`입니다. 발견의 출처 이슈를 반드시
  링크합니다.
- **내용**: `writing-issues` 규칙을 링크합니다. 네 덩어리 형식을 여기서 다시 적지 않습니다.

## skill이 하지 않는 것 (경계)

- **spec 폴더를 만들지 않습니다.** 반응형 발견 시점에는 spec을 쓸 만큼 알지 못해서 강제하면
  빈 폴더가 썩습니다. spec은 `brainstorming` 산출물이자 `working-an-issue` 3단계의 몫이고,
  빈 폴더는 working-an-issue의 `git log … docs/issues/` 점검을 거짓 양성으로 오염시킵니다.
- **브랜치를 파지 않습니다.** 이슈를 만드는 것과 착수는 별개입니다. 착수는 working-an-issue입니다.

## 크기

30~40줄을 넘기지 않습니다. Linear가 이미 보여주는 필드나 기존 규칙을 재설명하면 부풀어서
값을 잃습니다. when-테스트 / 필드 체크리스트(대부분 링크) / status 판단 / 연결 규칙 /
"spec·브랜치 안 함" 경계 — 그 외는 전부 링크입니다.

## 사용 예 (usecase)

### 흐름

```mermaid
sequenceDiagram
    participant 나 as 작업 중인 나
    participant IT as issue-tracking (rule)
    participant CI as creating-issues (skill)
    participant L as Linear

    Note over 나: APP-139로 CI convention 잡을 제거하다가<br/>"강제가 사라지면 사람 규율만 남는다"를 발견
    나->>IT: ④ 우회/후속 발견 순간
    IT-->>나: "후속이면 그 자리에서 creating-issues로"
    나->>CI: skill을 연다
    CI->>CI: when-테스트 — 되돌리기 어렵나? 예 (가드레일 공백)
    CI->>L: 이슈 생성 (필드·연결·상태 채움)
    Note over L: team=App · label=heymoa-ai · assignee=나<br/>status=Backlog (APP-139 병합이 선행)<br/>related=APP-139 · 제목 명사형
    CI-->>나: 만들고 끝냅니다. 브랜치·spec은 안 만듭니다
```

### 걸리는 예 vs 안 걸리는 예

같은 APP-139 작업 중 두 가지를 발견했다고 하겠습니다.

| 발견한 것 | when-테스트 | 결과 |
|---|---|---|
| CI 강제를 없애면 커밋 규약이 하네스 hook으로 옮겨져야 합니다 | 되돌리기 어렵고 지금 흐름 밖입니다 | **이슈로 만듭니다** — status `Backlog`(APP-139 병합이 선행), `related`=APP-139 |
| CLAUDE.md 문장에 오타가 하나 있습니다 | 그 자리서 고치면 끝납니다 | **이슈가 아닙니다** — 인라인으로 고칩니다 |

이 대비가 skill의 핵심입니다: **되돌리기 어렵거나 흐름을 끊는 것만** 이슈가 되고,
사소한 것은 그 자리에서 처리합니다.

### 만들어지는 이슈 (writing-issues 형식으로)

creating-issues는 필드·연결·상태만 채우고, **본문은 `writing-issues` 규칙**을 따릅니다 —
"왜 지금 / 할 일 / 조심할 것 / 성공 기준" 네 덩어리, spec은 나중에 working-an-issue가 링크합니다.

## 성공 기준

- 이슈를 만들 때 이 skill로 필드·연결이 일관되게 채워집니다.
- `writing-issues`와 중복 없이 링크로 연결됩니다.
- `issue-tracking`의 트리거에서 이 skill로 자연스럽게 이어집니다.
- harness README의 skill 표에 등재됩니다.
