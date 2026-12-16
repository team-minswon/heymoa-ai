# APP-1471 구현 검증

## 교차 리뷰

작성 주체는 Claude, 리뷰는 Codex CLI(`codex-cli 0.165.0`, `codex review`)다. 기준은 `origin/dev`(`86c9c1e68`), 대상은 `378221740`, 범위는 기준..대상의 `src`·`tests` 전체다. 입력에 `codex-review-prompt.md` 기준과 plan·spec 경로를 넣었다. 종료 0, 최종 결과 「P1·P2 지적 없음」이다. 한 회차로 끝났고 남은 지적은 없다. 그 뒤 커밋은 아티팩트와 이 문서뿐이라 제품 소스 변경은 없다.

## 검사

| 검사 | 결과 |
|---|---|
| Ruff / format | 통과 |
| mypy / import-linter | 통과 / 12 contracts kept |
| 단위(`pytest -n 4`) | 5152 passed, 1 xfailed |
| 통합(`tests/integration`, 직렬) | 503 passed |
| `pair and not eval` | 108 passed. server `heymoa-app:en-full-a105bf0a`(origin/dev `a105bf0a`), ai `heymoa-ai:en-full-app1471`(`ce440a565`) |

처음 전체 `pytest -n 4`에서 통합 478건이 에러였다. 공유 DB를 병렬로 써서 생긴 것이고, 직렬로 다시 돌린 위 결과가 근거다.

## 실측

이 브랜치 이미지를 OpenRouter 실험 키를 쓰는 짝 스택에 올리고 AMI 회의를 2배속으로 흘렸다. 영어 ES2003a는 관계 사건 1건이 `Basis for decision` / `Reason for decision`이고 한글은 0자다. 한국어 ES2003a는 관계가 0건이라 ES2003b를 더 돌렸고, 6종 10건이 기존 라벨·사유(「판단 근거」/「결정의 이유」, 「구체화」/「구체화」 등)로 남았다.

## 구현 중 바뀐 설계

첫 spec(`8cec9ea1`)은 근거 관계 사유 특례를 없애고 사유를 라벨로 통일하려 했다. 단위 테스트 `test_사람이_기각한_근거로는_다시_제안하지_않는다`가 실패해 사유가 기각 판정의 키임을 알았고, 특례를 언어별 정책 칸으로 옮기도록 spec을 고쳤다(`89262644`). tester가 배포 시점 영어 회의의 재제안 창을 찾아 받은 위험으로 적었다(`99d1320f`).
