---
name: creating-issues
description: Use when you discover follow-up work or a blocker mid-task in this repo and need to file a Linear issue (label heymoa-ai)
---

# 이슈 만들기

작업 중 후속이나 블로커를 발견했을 때 이슈를 일관되게 만듭니다. 이 skill은 만들고 연결하는
절차만 갖습니다. 본문을 어떻게 쓰는지는 [`writing-issues`](../../rules/writing-issues.md)에,
받아서 끝내는 흐름은 `work` 파이프라인에 있습니다.

## 만들기 전에 먼저 찾습니다

**이미 있는지부터 봅니다.** 우산이 여럿이라(`APP-318` 원인 규명, `APP-301` 관측성 등)
같은 주제가 흩어져 있습니다.

```bash
# 주제어로 훑고, 후보가 나오면 그 이슈의 댓글까지 읽습니다
list_issues  label=heymoa-ai  query="<주제어>"
list_comments  issueId=<후보>
```

**댓글까지 읽어야 합니다.** 본문만 보면 안 겹쳐 보이는데 착수 댓글에 이미 같은 진단이
적혀 있는 경우가 있습니다. 실제로 그것 때문에 하루에 이슈 여섯 개를 만들었는데 넷이
중복이었습니다. `APP-319`의 착수 댓글이 이미 결론까지 적어둔 상태였습니다.

겹치면 새로 만들지 않고 **그 이슈의 본문을 고칩니다.** 이미 만든 중복은 취소가 아니라
삭제합니다. 활성 이슈 250건 한도가 있어서 취소된 이슈도 자리를 찹니다. MCP에 삭제
도구가 없어 `.env`의 `LINEAR_API_KEY`로 GraphQL `issueDelete`를 부릅니다.

## 만들까, 말까

되돌리기 어렵거나 지금 흐름을 끊는 후속이면 이슈로 만듭니다. 지금 흐름을 막는 블로커도
이슈로 만들되, 선행이 안 풀렸으면 `Backlog`에 둡니다. 그 자리서 고치면 끝나는 사소한 것은
이슈가 아니니 인라인으로 고칩니다.

이슈를 **쪼개고 싶어지면 먼저 안 쪼개는 쪽을 봅니다.** 기준은
[`decomposing-issues`](../decomposing-issues/SKILL.md)에 있습니다.

## 비우지 않는 필드

team은 `App`, label은 `heymoa-ai`입니다.

assignee는 비우지 않습니다. 기본은 자기 자신이고, 비어 있으면 아무도 안 하는 것으로
읽힙니다([`issue-tracking`](../../rules/issue-tracking.md)).

제목은 명사형입니다. 서술어는 본문에 씁니다
([`landing-a-pr`](../landing-a-pr/SKILL.md)의 "명사형 제목").

본문은 [`writing-issues`](../../rules/writing-issues.md)의 네 덩어리를 따릅니다.
여기서 다시 적지 않습니다.

## status와 연결

지금 착수할 수 있으면 Todo, 선행 조건이 안 풀렸으면 Backlog입니다.

**발견의 출처 이슈는 `parent`로 겁니다.** 큰 작업을 쪼갠 것도, 작업 중에 튀어나온
파생도 같습니다. **출처가 이미 Done이어도 `parent`입니다** — 계보가 남아야 이 이슈가
왜 생겼는지를 다음 사람이 찾습니다. `related`는 계보가 아닌 참조에만 씁니다.

부모가 아직 살아 있으면 브랜치도 그 계층을 따릅니다
([`landing-a-pr`](../landing-a-pr/SKILL.md)).

## 하지 않는 것

spec 폴더나 파일을 만들지 않습니다. 본문의 `설계:` 링크도 생략할 수 있습니다
([`writing-issues`](../../rules/writing-issues.md)). spec은 `work` 파이프라인의 설계 단계가
관례 경로에 만듭니다.

브랜치도 파지 않습니다. 이슈를 만드는 것과 착수하는 것은 별개이고, 착수는
`work` 파이프라인의 일입니다.
