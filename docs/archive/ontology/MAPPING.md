# legacy 대조표 — 옛 경로가 어디로 갔나

작성: 2026-08-19 · 상태: **재구성 1 단계.** 코드 승계(3 단계)는 아직이다.

**이 디렉터리는 동결이다.** 고치지 않는다. 필요한 것은 새 자리로 승계하고 여기에 적는다.
계측 규약 §7 — *"버린 산출물 디렉터리를 남겨 두지 않는다"* 의 예외를 두는 대신,
**무엇이 죽었고 무엇이 옮겨갔는지를 여기가 답한다.**

## 옮겨간 것

| 옛 경로 | 새 경로 | 비고 |
|---|---|---|
| `work/experiments/REGULATIONS.md` | `docs/protocol/REGULATIONS.md` | 현행. 새 수를 내기 전에 읽는다 |
| `work/experiments/NUMBERS.md` | `docs/protocol/NUMBERS.md` | 현행. **수는 여기서만 가져온다** |
| `work/experiments/HANDOFF.md` | `docs/HANDOFF.md` | 현행 |
| `work/hypotheses.md` | `docs/protocol/hypotheses.md` | 가설 원장 |
| `work/role-vocabulary.json` | `docs/protocol/role-vocabulary.json` | 어휘 |
| `work/PRD-realtime-knowledge-layer-v3.md` | `docs/prd/` | ★ 유일한 현행 PRD |
| `work/architecture-2026-08-18.md` | `docs/` | ⚠ 13:37 판. 낡음 |
| `work/spec-2026-08-1[89]-*.md` | `docs/specs/` | 명세 여섯 |
| `work/research-2026-08-19-oss-and-eval-practice.md` | `ref/research/2026-08-19-oss-and-eval-practice.md` | 외부 조사 1차 |
| `work/prompts/` | `prompts/` | 프롬프트는 해시로 버저닝된다 |
| `work/migrations/` | `migrations/` | `0003_vector_lane` → `0003b_vector_lane` (번호 충돌 해소) |
| `script/` | `scripts/` | 운영 스크립트 |
| `example/` | `legacy/example/` | Neo4j Cypher 8. 나중 어댑터의 참고 |
| `work/experiments/labels/*.tsv` | `docs/protocol/labels/` | 손 판정. 기계가 읽는 정본 (§7) |

## 아직 안 옮긴 것 — 이관 3~7 단계

| 옛 경로 | 갈 곳 | 판정 기준 |
|---|---|---|
| `legacy/work/WS4-live-retrieval/src/live/` | `src/heymoa_ontology/{contracts,ports,adapters}` | 이미 그 형태다. 거의 그대로 승계 |
| `legacy/work/scripts/` (129 개) | 축·파이프라인으로 흡수 **또는 동결** | **v52~v70 또는 NUMBERS 가 인용하는 것만** 승계 |
| `legacy/work/experiments/data/` | `datasets/<출처>-<단위>-<크기>/` | 비식별 후 `curated/`. 원문은 `raw/` (미커밋) |
| ↳ `data-public/labels-*` | ✅ `datasets/meetings-segments-2222/` | **이관 완료.** 34% 가 오류였고 절반이 단일 라벨이었다 |
| `legacy/work/experiments/v*.md` (70 개) | `experiments/vNNN-*/report.md` | ★ 번호를 새로 매기지 않는다. 이력이다 |
| `legacy/work/viz/` | `src/heymoa_ontology/eval/report` | 뷰어 산출 |
| `legacy/work/WS4-live-retrieval/migrations/` | — | ☠ **다른 DB(`heymoa_poc`)다.** 현행 `live.*` 가 대체했다. 승계하지 않는다 |

## 죽은 것

```
work/WS1-dataset · WS2-ontology-viz · WS3-boundary   ★ 디렉터리가 만들어진 적이 없다
                                                     work/README §2 의 계획만 있었다
work/erd-history/                                    ★ 규약만 있고 실물이 없었다
                                                     → docs/erd/ 가 이제 그 자리다
```

## ☠ 읽는 사람에게

```
① 여기 있는 회차 문서의 수치를 인용하지 않는다.  docs/protocol/NUMBERS.md §0 철회표를 먼저 본다
② legacy/work/experiments/data/ 와 legacy/work/review/ 에는 회의 원문이 있다.  .gitignore 가 막는다
③ legacy 를 세 회차 안에 반복해 열게 되면 그건 동결 대상이 아니라 승계 대상이다
```
