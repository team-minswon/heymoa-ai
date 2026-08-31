# ruff: noqa: F401, I001
from tests.unit.application.live.dispatch.cases_1 import (
    test_한_runKey로_PREPARED를_저장한_뒤_apply하고_watermark를_전진합니다,
    test_PREPARED와_UNKNOWN은_classifier없이_recovery부터_조회합니다,
    test_recovery_404일_때만_같은_runKey와_exact_bytes로_PUT합니다,
    test_recovery_일시_실패는_attempt와_watermark를_그대로_둡니다,
    test_recovery는_payload전_예산을_안_깎고_cycle마다_fresh_deadline을_씁니다,
    test_inactive_lane은_note_외부호출을_하지_않습니다,
    test_lock을_못_잡으면_note_외부호출을_하지_않습니다,
    test_payload전_실패는_같은_runKey로_누적하고_세번째에_포기합니다,
)

from tests.unit.application.live.dispatch.cases_2 import (
    test_payload전_retry가_성공하면_같은_row를_PREPARED로_승격합니다,
    test_active_retry중_회의가_끝나면_boundary를_저장하고_같은_runKey로_재개합니다,
    test_PREPARED_recovery는_discovery_boundary를_저장하지_않고_GET_first입니다,
    test_retry_snapshot이_바뀌어도_runKey를_유지하고_final_snapshot만_codec에_갑니다,
    test_recovery_IN_PROGRESS는_같은_runKey로_다시_PUT합니다,
    test_재전송_상한을_넘으면_ABANDONED로_전진합니다,
    test_상한은_나가기_전에_셉니다,
    test_recovery_GET_실패도_상한을_탑니다,
    test_payload_전_실패는_재전송_상한을_안_깎습니다,
    test_server가_돌아오면_상한_전에_이어집니다,
    test_상한_뒤에도_server가_끝냈으면_그것을_따릅니다,
    test_상한_소진은_그_사유로_기록합니다,
    test_상한_소진_사유가_지표에도_실립니다,
    test_recovery_REJECTED_OUTPUT도_같은_terminal_reason을_기록합니다,
    test_첫_snapshot_409는_attempt를_만들지_않습니다,
    test_retry_row의_snapshot_409는_STALE_null로_닫습니다,
    test_apply_result만_processed_abandoned_watermark를_전진합니다,
    test_REJECTED_INVALID는_거절_사유를_남기고_lane을_살립니다,
    test_거절로_끝난_배치의_다음_배치는_정상_처리됩니다,
    test_거절된_구간을_다음_배치가_다시_읽지_않습니다,
    test_apply_UNKNOWN은_watermark를_유지하고_다음_tick에_GET_first입니다,
)

from tests.unit.application.live.dispatch.cases_3 import (
    test_PREPARED_PUT_connect_failure는_count없이_보존하고_GET_first로_복구합니다,
    test_apply_block은_PREPARED를_보존하고_resume뒤_GET_first입니다,
    test_stale_terminal_다음_tick은_새_runKey_bytes만_PUT합니다,
    test_pre_snapshot_block은_lane만_막고_attempt를_만들지_않습니다,
    test_segments_note_boundary_mismatch는_contract_lane만_막습니다,
    test_종료_boundary가_남았는데_page가_비면_contract_lane을_막습니다,
    test_snapshot_note_mismatch는_contract_lane만_막습니다,
    test_snapshot_block은_lane만_막고_attempt를_만들지_않습니다,
    test_snapshot_state_max_mismatch는_contract_lane만_막습니다,
    test_segments가_discovery_max를_넘으면_contract_lane만_막습니다,
    test_segments_sequence_gap은_contract_lane만_막습니다,
)

from tests.unit.application.live.dispatch.cases_4 import (
    test_codec_canonicalization_실패는_retry가_아니라_contract_lane을_막습니다,
    test_classifier_contract_실패는_retry가_아니라_lane을_막습니다,
    test_classifier_인증_실패는_lane을_BLOCKED_AUTH로_세웁니다,
    test_classifier_예상밖_실패는_durable_상태를_바꾸지_않습니다,
    test_recovery_contract_block은_attempt를_보존합니다,
    test_PREPARED_저장_직후_crash는_다음_tick에_GET_first로_복구합니다,
    test_첫_durable_write전_crash는_새_runKey와_classifier를_허용합니다,
    test_PUT_commit_직후_crash는_다음_tick에_GET_first로_복구합니다,
    test_cancellation은_retry로_바꾸지_않고_전파합니다,
    test_종료_backlog는_tick마다_평시_batch_하나씩_처리합니다,
    test_회의_둘은_서로를_기다리지_않고_같이_돕니다,
    test_동시_실행_상한을_넘으면_lock_밖에서_기다립니다,
)
