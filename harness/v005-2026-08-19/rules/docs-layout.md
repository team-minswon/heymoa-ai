# 문서를 쓰는 자리

**설계 문서는 이 레포에 없습니다.** PRD 와 spec 은 `docs` 레포의
`projects/PRO-N-<이름>/` 아래에 있고 `/moa:prd` · `/moa:spec` 이 씁니다.
이 레포에는 이슈별 폴더에 구현 계획을 남깁니다.

```
docs/issues/APP-<번호>-<영문-slug>/
  plan.md        /moa:plan 의 산출물. 이슈 브랜치 안
  review.md      피어 리뷰 회차와 남은 P1·P2
  artifact.html  내릴 때 남기는 한 장
```

날짜는 붙이지 않습니다. 순서는 이슈 번호가 이미 알려주고 날짜는 Linear 에 있습니다.
slug 는 브랜치명과 같게 씁니다(`feat/app-123/observability` → `APP-123-observability`).
한 문서가 여러 이슈에 걸치면 부모 이슈 번호를 씁니다.

## `docs/` 의 나머지와 섞지 않습니다

| 어디 | 무엇 | 수명 |
|---|---|---|
| `docs/issues/` | 정해진 것을 어떻게 구현하나 | 작업과 함께 굳습니다 |
| `docs/design/` · `docs/llmops/` | 지금 시스템이 어떻게 생겼나 | 코드가 바뀌면 같이 고칩니다 |
| `docs/decisions/` | 왜 그렇게 정했나, 언제 뒤집나 | 뒤집힐 때까지 삽니다 |
| `docs/reports/<lane>/<시각>-<실험>/` | 벤치마크 실험의 연구 보고서(`python -m benchmarks publish` 가 씁니다) | 발행한 뒤 고치지 않습니다. `exp/*` 에서 커밋하고 그 폴더만 별도 squash 로 `dev` 에 들어갑니다 |
| `docs/ideation/` · `docs/archive/` | 옛 하네스가 남긴 것 | 안 고칩니다. 읽기만 합니다 |

이슈가 없는 작업물은 `docs/issues/` 에 넣지 않습니다. 계속 쓰는 것이면 `design/`,
결정이면 `decisions/`, 작업이 끝난 뒤 더 수정하지 않을 자료라면 `archive/` 에 둡니다.

superpowers 두 skill 의 기본 경로(`docs/superpowers/specs/`·`plans/`)는 쓰지 않습니다.
둘 다 사용자 설정이 기본값을 덮는다고 밝히고 있고, 이 레포의 설정이 위 경로입니다.
