# dogfood — reviewing-before-commit를 APP-135 자신에게

`reviewing-before-commit` skill의 첫 실전 대상은 이 PR 자신이다. skill 지시대로
독립 subagent 1개를 띄워 `git diff dev...HEAD`(16파일, 문서·skill 저작)를 5차원으로
직렬 순회했다. diff가 문서 위주이고 차원이 서로를 참조하므로 직렬이 맞았다.

## 판정: GREEN

내가 쓴 skill을 내가 채점하면 편향되므로 독립 subagent가 봤다. 실지적을 냈고,
가장 값진 것은 diff-로컬 린터나 단일 파일 codex 패스로는 못 잡는 **교차 파일·레포 규약
추론**을 요구했다. codex 중복·잡음이 아니다. 이건 skill 폐기 조건의 첫 GREEN 데이터포인트다.

## 리뷰가 낸 것과 처리

| ID | 심각도 | 지적 | 처리 |
|---|---|---|---|
| H1 | High | ADR이 dogfood를 과거형으로 단언 + 없는 `dogfood.md` 링크 | **해소** — 이 파일 생성으로 링크가 살고 주장이 참이 됨 |
| M2 | Med | v002 저작됐으나 심링크가 아직 v001 | **예정** — plan T7(심링크 승격)에서. 병합 전 실행 |
| M3 | Med | 폐기 조건이 4곳 중복·드리프트 (레포 DRY 규칙 위반) | **부분 수정** — SKILL 배너 2개에서 정확한 숫자를 빼고 ADR을 원본으로 링크. ADR + README 인덱스 2곳만 남김 |
| M4 | Med | skill의 `repo-conventions`가 "존댓말"만 적어, 평어로 쓰는 docs/ADR을 오탐 | **되돌림** — 처음엔 평어 분리를 인코딩했으나, codex C2가 "규칙은 문서도 존댓말"을 지적. 사용자 결정으로 **전부 존댓말**이 원본이 됨. 평어 docs를 잡는 건 오탐이 아니라 올바른 동작. 기존 문서 존댓말 재작성은 후속 이슈 |
| L5 | Low | "Agent 툴" 명칭이 부정확(guess) | **반려** — 이 환경의 툴명이 실제로 `Agent`. 리뷰어도 guess로 표시 |

## 이 dogfood가 증명한 것

- **skill이 자기 결함을 잡았다(M4).** 강제하려던 규칙(존댓말/평어)을 스스로 틀리게 적고 있었다.
  선제 skill을 dogfood 없이 배포했으면 다음 이슈마다 ADR·spec을 오탐했을 것이다
- **레포 DRY 규칙 위반(M3)을 교차 파일로 잡았다** — codex 단일 패스가 놓치기 쉬운 자리
- Critical 0, High 1(해소). 게이트 통과

## 남은 것

- M2는 T7에서 심링크를 v002로 승격하며 해소한다. 승격 전에는 v002가 저작만 되고 비활성이다
