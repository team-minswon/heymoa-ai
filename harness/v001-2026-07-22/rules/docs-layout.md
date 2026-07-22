# 문서를 어디에 쓰나

**설계와 계획은 `docs/work/<시작일>-APP-<번호>-<영문-slug>/`에 씁니다.**
`spec.md`(brainstorming)와 `plan.md`(writing-plans) 둘입니다.

superpowers 두 skill의 기본 경로(`docs/superpowers/specs/`·`plans/`)를 **쓰지 마세요.**
둘 다 "사용자 설정이 기본값을 덮는다"고 명시하고 있고, 이 레포의 설정이 위 경로입니다.

이슈가 없는 작업은 번호를 뺍니다 — `docs/work/2026-07-22-repo-knowledge-structure/`.
자세한 규칙(날짜 고정, 여러 이슈에 걸칠 때)은 `working-an-issue` skill의 3단계에 있습니다.

`docs/`의 나머지와 섞지 마세요.

| 어디 | 무엇 | 수명 |
|---|---|---|
| `docs/work/` | 그때 그 이슈를 어떻게 판단했나 | 그 작업과 함께 굳습니다 |
| `docs/design/` · `docs/llmops/` | 지금 시스템이 어떻게 생겼나 | 코드가 바뀌면 같이 고칩니다 |
| `docs/decisions/` | 왜 그렇게 정했나, 언제 뒤집나 | 뒤집힐 때까지 삽니다 |
