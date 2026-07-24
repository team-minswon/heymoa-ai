# 문서를 어디에 쓰나

**이슈 하나가 폴더 하나입니다.**

```
docs/issues/APP-<번호>-<영문-slug>/
  spec.md      brainstorming의 산출물
  plan.md      writing-plans의 산출물
```

superpowers 두 skill의 기본 경로(`docs/superpowers/specs/`·`plans/`)를 **쓰지 마세요.**
둘 다 사용자 설정이 기본값을 덮는다고 밝히고 있습니다. 이 레포의 설정이 위 경로입니다.

날짜는 안 붙입니다. 순서는 이슈 번호가 이미 알려주고, 날짜는 Linear에 있습니다.
slug는 브랜치명과 같게 씁니다(`feat/app-123/observability` → `APP-123-observability`).
한 문서가 여러 이슈에 걸치면 **부모 이슈 번호**를 씁니다.

`docs/`의 나머지와 섞지 마세요.

| 어디 | 무엇 | 수명 |
|---|---|---|
| `docs/issues/` | 그 이슈를 어떻게 판단했나 | 작업과 함께 굳습니다 |
| `docs/design/` · `docs/llmops/` | 지금 시스템이 어떻게 생겼나 | 코드가 바뀌면 같이 고칩니다 |
| `docs/decisions/` | 왜 그렇게 정했나, 언제 뒤집나 | 뒤집힐 때까지 삽니다 |
| `docs/archive/` | 이슈 체계 이전의 설계 | 안 고칩니다. 읽기만 합니다 |

**이슈가 없는 작업물을 `docs/issues/`에 넣지 마세요.** 계속 쓰는 것이면 `design/`,
결정이면 `decisions/`, 그때 끝나고 안 고칠 것이면 `archive/`에 둡니다.
