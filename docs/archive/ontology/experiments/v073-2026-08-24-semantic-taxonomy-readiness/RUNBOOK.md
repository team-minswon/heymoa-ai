# v073 execution handoff

상태: **구현 검증·AI silver 유형판 완료, 추가 유형 회의·사람 semantic 주석·7일 repeat 대기**

모든 raw packet, 비교 row, 결정 원장, Batch JSONL/응답/receipt/ledger는 Git에서 무시되는
`work/annotation/v073/` 아래에 둔다. 아래 명령은 repository root와 clean revision에서 실행한다.
실제 `batch-submit` 전에는 dataset hash에 묶인 승인 receipt가 반드시 있어야 한다.
실행일이 바뀌면 공식 가격을 다시 확인해 execution-day pricing snapshot을 새로 동결한다.

```sh
# 1. AI silver session type 판정 검증 후 quota 충족 시 seed 기반 split 생성
uv run kg v073 type-check experiments/v073-2026-08-24-semantic-taxonomy-readiness/session-types.tsv
uv run kg v073 sample experiments/v073-2026-08-24-semantic-taxonomy-readiness/session-types.tsv \
  --per-type 2 --out work/annotation/v073/calibration.txt
uv run kg v073 sample experiments/v073-2026-08-24-semantic-taxonomy-readiness/session-types.tsv \
  --per-type 10 --exclude work/annotation/v073/calibration.txt \
  --out work/annotation/v073/locked.txt
uv run kg v073 repeat-sample \
  experiments/v073-2026-08-24-semantic-taxonomy-readiness/session-types.tsv \
  work/annotation/v073/locked.txt --out work/annotation/v073/repeat.txt

# 2. Calibration: 사람 주석·수집 후 codebook/prompt/config를 확정하고 commit
uv run kg v073 packet-prepare datasets/meetings-sessions-88 \
  --sessions work/annotation/v073/calibration.txt --rater human-a --role human \
  --split calibration --out work/annotation/v073/human-calibration
uv run kg v073 review-serve work/annotation/v073/human-calibration
uv run kg v073 packet-collect work/annotation/v073/human-calibration

# 3. clean revision에서 type/splits/completed calibration까지 하나의 lock으로 동결
uv run kg v073 freeze --types experiments/v073-2026-08-24-semantic-taxonomy-readiness/session-types.tsv \
  --calibration work/annotation/v073/calibration.txt --locked work/annotation/v073/locked.txt \
  --repeat work/annotation/v073/repeat.txt \
  --calibration-packet work/annotation/v073/human-calibration \
  --out work/annotation/v073/study-lock.json
```

Locked human/model packet은 모두 `packet-prepare --split locked --lock
work/annotation/v073/study-lock.json`으로 만든다. 모델 packet마다 다음 순서를 지킨다.

```sh
uv run kg v073 batch-prepare work/annotation/v073/model-locked \
  --lock work/annotation/v073/study-lock.json \
  --out work/annotation/v073/model-locked.batch.jsonl \
  --audit work/annotation/v073/model-locked.plan-audit.json
uv run kg v073 batch-submit work/annotation/v073/model-locked \
  --lock work/annotation/v073/study-lock.json \
  --input work/annotation/v073/model-locked.batch.jsonl \
  --audit work/annotation/v073/model-locked.plan-audit.json \
  --approval work/annotation/v073/data-approval.json \
  --calibration work/annotation/v073/calibration.txt --locked work/annotation/v073/locked.txt \
  --submission work/annotation/v073/model-locked.submission.json
uv run kg v073 batch-collect work/annotation/v073/model-locked \
  --lock work/annotation/v073/study-lock.json \
  --input work/annotation/v073/model-locked.batch.jsonl \
  --submission work/annotation/v073/model-locked.submission.json \
  --output work/annotation/v073/model-locked.output.jsonl \
  --audit work/annotation/v073/model-locked.batch-audit.json
```

Blind human/model 완료 뒤 `compare`로 disagreement ID를 만들고, original human이 모든 ID를
`KEEP_HUMAN|ACCEPT_MODEL|MERGED|EXCLUDE`와 timezone-aware `decided_at`으로 정확히 한 번
판정하고, 각 결정에 이를 구현하는 `final_unit_ids`를 명시한다. 별도
`human-a-adjudicated` packet을 완성한 다음 `adjudicate --decisions ...`로 audit을
만든다. Locked 완료 7일 뒤 같은 rater/role과 frozen repeat split으로 repeat packet을 만들고
모델 Batch도 독립 재실행한다.

최종 `score`에는 study lock, 다섯 packet(human, human-repeat, model, model-repeat,
adjudicated), adjudication audit, locked/repeat Batch audit, frozen type TSV를 모두 제공한다.
그중 하나라도 hash·split·rater·dataset·revision이 다르거나 sample design이 어긋나면
`INVALID_RUN` 또는 command failure로 닫힌다. `finalize` 산출물만 tracked aggregate report로
옮기며 raw transcript, label, decision row, model response는 옮기지 않는다.
