---
name: creating-issues
description: Use when you discover follow-up work or a blocker mid-task in this repo and need to file a Linear issue (label heymoa-ai)
---

# 이슈를 만드는 절차

작업 중 **후속·블로커를 발견했을 때** 이슈를 일관되게 만듭니다.
내용을 어떻게 쓰는지는 [`writing-issues`](../../rules/writing-issues.md)가, 만든 이슈를
받아 끝내는 흐름은 [`working-an-issue`](../working-an-issue/SKILL.md)가 갖습니다.
이 skill은 **만들고 연결하는 절차**만 갖습니다.

## 만드나, 마나 — when 테스트

**되돌리기 어렵거나 지금 흐름을 끊는 것만** 이슈입니다.

| 발견한 것 | 어떻게 |
|---|---|
| 되돌리기 어렵고 지금 흐름 밖의 후속 | 이슈로 만듭니다 |
| 지금 흐름을 막는 블로커 | 이슈로 만들고, 선행이 안 풀렸으면 `Backlog` |
| 그 자리서 고치면 끝나는 사소한 것 | **이슈 아닙니다.** 인라인으로 고칩니다 |

## 필드 — 비우지 않습니다

- team=`App` · label=`heymoa-ai`
- assignee: 비우지 않습니다. 기본은 자기 자신입니다 — 빈 assignee는 아무도 안 하는 것으로
  읽힙니다([`issue-tracking`](../../rules/issue-tracking.md))
- 제목: 명사형입니다. 서술어는 본문에 씁니다([working-an-issue "제목은 명사형"](../working-an-issue/SKILL.md))
- 본문: [`writing-issues`](../../rules/writing-issues.md)의 네 덩어리를 따릅니다. **여기서 다시 적지 않습니다**

## status — Todo인가 Backlog인가

- 지금 착수할 수 있으면 **Todo**입니다
- 선행 조건이 안 풀렸으면 **Backlog**입니다 (블로커가 풀리면 Todo로 올립니다)

## 연결

- 큰 작업의 하위면 `parent`, 단순 참조면 `related`입니다
- **발견의 출처 이슈를 반드시 링크합니다** — 왜 이게 생겼는지가 거기 있습니다

## 하지 않는 것

- **spec 폴더·파일을 만들지 않습니다.** 발견 시점엔 spec을 쓸 만큼 알지 못합니다. 본문 끝
  `설계:` 줄은 spec이 **놓일 경로**(`docs/issues/APP-<n>-<slug>/spec.md`)를 미리 가리키는
  forward 링크입니다 — 경로만 적고 파일은 `working-an-issue` 3단계가 만듭니다
- **브랜치를 파지 않습니다.** 만드는 것과 착수는 별개입니다. 착수는 `working-an-issue`입니다
