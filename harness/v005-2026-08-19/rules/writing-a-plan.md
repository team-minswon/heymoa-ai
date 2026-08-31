# plan 을 쓰는 규칙

plan.md 는 `/moa:plan` 이 씁니다. 이 장은 **이 레포가 그 산출물에 요구하는 기준**이고,
plan 을 검토하는 사람과 plan 대로 구현하는 implementer 가 같이 봅니다.

## 배치를 적어야 plan 입니다

각 작업이 **어느 레이어의 어느 폴더**에 앉는지를 plan 이 적습니다. 안 적으면
implementer 가 정하게 되고, 방향이 틀리면 `lint-imports` 가 막아서 그제야
되돌아옵니다 — 그 왕복이 plan 한 줄보다 비쌉니다. 판정은 [`writing-code.md`](writing-code.md) 의
배치 흐름도를 씁니다.

## 순서와 의존을 그림 한 장으로

작업 순서·의존 그래프 1장은 필수입니다 (`flowchart LR` 또는 `gantt`,
[`visualize.md`](visualize.md)). 문단으로 풀어 쓴 순서는 세 단계만 넘어도 안 읽힙니다.

## 단계마다 판정 기준을 답니다

"~를 구현한다"로 끝나는 단계는 끝났는지 알 수 없습니다. **무엇이 초록이면 그 단계가
끝난 것인지** — 어떤 테스트, 어떤 명령, 어떤 관측 — 를 단계마다 한 줄로 적습니다.

## 실패 경로를 계획에 넣습니다

정상 경로만 있는 plan 은 절반입니다. 도메인 거절·계약 위반·취소·시간 초과가
이 변경의 어디를 지나가는지, tester 가 무엇을 깨뜨려 봐야 하는지를 적습니다.
갈래의 목록은 [`contracts.md`](contracts.md)·[`concurrency.md`](concurrency.md) 입니다.

## 어휘는 용어집으로

plan 의 식별자·개념 이름은 docs 용어집을 따릅니다. plan 이 새 은유를 만들면
그 은유가 코드로 굳습니다 — watermark 가 그렇게 태어났습니다.

## plan 이 틀리면 문서를 먼저 고칩니다

구현 중에 plan 이 틀린 것을 알게 되면 **코드만 다르게 가지 않습니다.** plan 을
고치고 그 다음 코드를 고칩니다. 코드만 가면 plan 이 거짓말이 되고, 다음 사람이
그것을 믿습니다. ([`dividing-the-work.md`](dividing-the-work.md))
