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

## 쪼개는 기준

티켓 하나 = PR 하나 = 리뷰 하나 = 되돌림 하나입니다. 리뷰어가 하나를 반려하면서 이웃은
승인할 수 있는 경계에서만 자릅니다. 이건 `writing-plans`의 태스크 right-sizing과 같은
원리입니다. 근거 없이 잘게 쪼개면 리뷰가 조각조각 나고, 독립 서브시스템을 한 티켓에
묶으면 반려가 전부를 되돌립니다.

## blocking 순서 남기는 법

```mermaid
flowchart LR
    A["티켓 A<br/>(선행)"] -->|blocks| B["티켓 B<br/>(후행)"]
    A -.->|A 병합 전| S1["B는 Backlog"]
    A ==>|A 병합 후| S2["B를 Todo로"]
```

순서 의존은 Linear relation `blocks`/`blocked by`로 겁니다. 선행이 안 풀린 티켓은
`Backlog`에 두고, 풀리면 `Todo`로 올립니다. 무인 루프는 이 status로 실행 순서를 읽습니다
(`working-an-issue` 1단계: Todo만 착수, Backlog는 아직 막힌 것). blocking을 relation
대신 댓글로만 남기면 루프가 못 읽습니다.

## 생성은 위임

티켓 생성·필드·연결은 [`creating-issues`](../creating-issues/SKILL.md)가 갖습니다. 여기서
그 절차를 다시 적지 않습니다.

## 하지 않는 것

- 근거 없이 잘게 쪼개기
- blocking을 relation이 아니라 댓글로만 남기기
- 독립 서브시스템을 한 티켓에 묶기
