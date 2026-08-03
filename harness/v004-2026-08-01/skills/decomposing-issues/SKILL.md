---
name: decomposing-issues
description: Use when an issue is too large for one PR and must be split into smaller tickets with an explicit blocking order before work starts
---

# 이슈 쪼개기

한 이슈가 PR 하나로 안 끝날 만큼 크면, 착수 전에 작은 티켓들로 나누고 그 사이에 순서
의존을 명시합니다. 이 skill은 **무엇을 어떤 blocking 순서로** 쪼갤지만 정합니다. 티켓을
실제로 만들고 연결하는 절차는 여기서 복제하지 않습니다.

## 언제 여나

한 이슈가 커밋 여럿, 서브시스템 여럿이라 PR 하나에 담기지 않을 때 엽니다. 착수하기 전,
브랜치를 파기 전에 나눕니다.

## 먼저 안 쪼개는 쪽을 봅니다

**기본은 안 쪼개는 것입니다.** 할 일을 두 절로 가르는 것이 이슈를 둘로 가르는 것보다
거의 항상 낫습니다. 이슈가 늘면 읽는 사람이 전체를 못 봅니다.

쪼개는 근거로 안 되는 것들입니다.

| 이유 | 왜 근거가 아닌가 |
|---|---|
| 할 일이 많다 | 체크박스를 늘리면 됩니다 |
| 단계가 여럿이다 | 절을 나누면 됩니다 |
| 본문이 길다 | 근거를 spec으로 보내면 됩니다 |
| 나중에 따로 볼 것 같다 | 그때 쪼갭니다 |

## 쪼개는 기준

티켓 하나 = PR 하나 = 리뷰 하나 = 되돌림 하나입니다. 리뷰어가 하나를 반려하면서 이웃은
승인할 수 있는 경계에서만 자릅니다. 이건 `writing-plans`의 태스크 right-sizing과 같은
원리입니다. 근거 없이 잘게 쪼개면 리뷰가 조각조각 나고, 독립 서브시스템을 한 티켓에
묶으면 반려가 전부를 되돌립니다.

## 한 겹 더 쪼갤 때

서브이슈를 또 쪼개는 것은 **모듈이 달라서 한 PR로는 리뷰가 안 될 때뿐**입니다. 그때는
그 이슈의 서브이슈를 만들고 브랜치를 한 겹 더 팝니다. **이슈 계층이 곧 브랜치 계층입니다.**

```
dev
 └─ feat/app-350/agent-responsiveness       부모. 통합 자리입니다
     └─ fix/app-356/langgraph-contracts     서브이슈
         ├─ fix/app-360/roles-table         모듈이 달라 쪼갠 것
         └─ fix/app-361/internal-import
```

자식 PR은 `dev`가 아니라 부모 브랜치로 올립니다. 부모는 자식이 다 들어온 뒤에 한 번
`dev`로 갑니다.

**쪼갠 자식은 병합되는 순간 삭제됩니다.** 활성 이슈 한도가 있어서 흡수된 이슈를 쌓아두지
않습니다. 지우기 전에 squash 본문에 이름을 남기는 것이 유일한 기록이고, 그 절차는
[`landing-a-pr`](../landing-a-pr/SKILL.md)에 있습니다. 지워질 것을 알고 쪼개세요.
**기록이 남을 가치가 없는 경계면 애초에 쪼갤 경계가 아닙니다.**

## blocking 순서 남기는 법

```mermaid
flowchart LR
    A["티켓 A<br/>(선행)"] -->|blocks| B["티켓 B<br/>(후행)"]
    A -.->|A 병합 전| S1["B는 Backlog"]
    A ==>|A 병합 후| S2["B를 Todo로"]
```

순서 의존은 Linear relation `blocks`/`blocked by`로 겁니다. 선행이 안 풀린 티켓은
`Backlog`에 두고, 풀리면 `Todo`로 올립니다. 무인 루프는 이 status로 실행 순서를 읽습니다
(Todo만 착수하고 Backlog는 아직 막힌 것입니다). blocking을 relation
대신 댓글로만 남기면 루프가 못 읽습니다.

## 생성은 위임

티켓 생성·필드·연결은 [`creating-issues`](../creating-issues/SKILL.md)가 갖습니다. 여기서
그 절차를 다시 적지 않습니다.

## 하지 않는 것

- 근거 없이 잘게 쪼개기
- blocking을 relation이 아니라 댓글로만 남기기
- 독립 서브시스템을 한 티켓에 묶기
- 자식 PR을 부모 브랜치가 아니라 `dev`로 올리기
- 흡수한 이슈 이름을 squash 본문에 안 적고 지우기
