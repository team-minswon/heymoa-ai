# 문서를 쓰는 자리

이슈 하나가 폴더 하나입니다.

```
docs/ideation/APP-<번호>-<영문-slug>.md    ideate 의 산출물. 브랜치 전이라 dev 에 바로
docs/issues/APP-<번호>-<영문-slug>/
  plan.md                                  work 10-plan 의 산출물. 브랜치 안
```

**둘을 가르는 것은 브랜치입니다.** `ideate` 는 이슈가 생기기 직전에 돌아서 브랜치가
없습니다. 그 산출물을 이슈 폴더에 쓰면 `dev` 가 이슈 브랜치와 무관하게 더러워집니다.

`docs/ideation/` 은 **무엇을 왜 하기로 했나**이고 나중에 안 고칩니다. 그때 그렇게
판단한 이력입니다. `plan.md` 는 **어떻게 할 것인가**이고 코드와 함께 굳습니다.

superpowers 두 skill의 기본 경로(`docs/superpowers/specs/`·`plans/`)는 쓰지 않습니다.
둘 다 사용자 설정이 기본값을 덮는다고 밝히고 있고, 이 레포의 설정이 위 경로입니다.

날짜는 붙이지 않습니다. 순서는 이슈 번호가 이미 알려주고 날짜는 Linear에 있습니다.
slug는 브랜치명과 같게 씁니다(`feat/app-123/observability` → `APP-123-observability`).
한 문서가 여러 이슈에 걸치면 부모 이슈 번호를 씁니다.

## `docs/`의 나머지와 섞지 않습니다

| 어디 | 무엇 | 수명 |
|---|---|---|
| `docs/ideation/` | 무엇을 왜 하기로 했나 | 안 고칩니다. 그때의 판단입니다 |
| `docs/issues/` | 그것을 어떻게 할 것인가 | 작업과 함께 굳습니다 |
| `docs/design/` · `docs/llmops/` | 지금 시스템이 어떻게 생겼나 | 코드가 바뀌면 같이 고칩니다 |
| `docs/decisions/` | 왜 그렇게 정했나, 언제 뒤집나 | 뒤집힐 때까지 삽니다 |
| `docs/archive/` | 이슈 체계 이전의 설계 | 안 고칩니다. 읽기만 합니다 |

이슈가 없는 작업물은 `docs/issues/`에 넣지 않습니다. 계속 쓰는 것이면 `design/`,
결정이면 `decisions/`, 그때 끝나고 안 고칠 것이면 `archive/`에 둡니다.
