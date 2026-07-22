---
date: 2026-07-22
scope: harness
status: active
---
# 설계 전에 만든 하네스를 전부 걷어낸다

**맥락** — 스캐폴드 단계인데 하네스부터 만들었다. 무엇이 필요한지 알기 전에 도입한 것들이라
폴더가 지저분해지고 작업마다 병목이 하나씩 늘었다.

**결정** — 네 가지를 걷어냈다.

| 걷어낸 것 | 왜 |
|---|---|
| 세션 기록 훅 (`UserPromptSubmit`·`Stop` → `.harness/sessions/`) | 대화록이 리포를 무겁게 했고, 정작 나중에 다시 보는 건 결정 문서였다 |
| `contracts/` 미러 8개 | 원본이 `../docs/contracts/`에 있는데 사본을 뒀다. 사본은 원본보다 낡고, 어느 쪽이 맞는지 매번 확인해야 했다 |
| `.harness/` (CHANGELOG · README · discipline) | 이름이 [Harness.io](https://developer.harness.io/docs/platform/git-experience/configure-git-experience-for-harness-entities/)의 파이프라인 디렉터리 규약과 겹친다. 그리고 릴리스가 없는 것에 릴리스 형식(Keep a Changelog)을 씌운 게 어색했다 |
| agent 3종 (planner·implementer·verifier) | superpowers의 SDD가 주는 역할과 겹쳤다. 겹치면 어느 쪽이 이기는지 알 수 없다 |

`docs/work/`(당시 `docs/superpowers/specs/`)의 2026-07-21자 스펙 2장도 지웠다. 삭제된 것들을 전제로 쓰여서
지금 구조와 안 맞는다.

**기각한 대안** — 고쳐 쓰기. 참조를 하나씩 고치면 삭제된 것의 흔적이 남아서, 다음에 읽는 사람이
"이게 왜 이렇게 생겼나"를 매번 재구성해야 한다. 백지가 싸다.

**되돌리는 조건**

- 세션 기록 — 리뷰 판정이 PR 코멘트로도 안 남아서 실제로 정보가 사라지는 게 확인될 때
- 역할 agent — SDD 기본 역할로 돌려보고 계약·레이어 위반이 리뷰를 통과할 때
- `contracts/` 미러 — `../docs/`를 못 읽는 환경(CI 컨테이너 등)이 생길 때. 그때도 미러가 아니라
  submodule이나 패키지로 당긴다

전문: [지식 구조 재설계](../work/2026-07-22-repo-knowledge-structure/spec.md)
