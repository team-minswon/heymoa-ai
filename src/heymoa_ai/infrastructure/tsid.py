"""13자 TSID 발급 — server의 hypersistence `@Tsid`와 같은 Crockford Base32입니다.

계약이 `^[0-9A-HJKMNP-TV-Z]{13}$`로 정했고 server는 디코드하지 않습니다. 상위 42비트가
경과 밀리초, 하위 22비트가 난수입니다. **난수 22비트만으로는 같은 밀리초에 겹쳐서**,
직전 발급값보다 반드시 큰 값을 내보내 프로세스 안에서 유니크를 보장합니다.
"""

import secrets
import threading
import time

# Crockford Base32 — I·L·O·U를 뺀 32자입니다 (계약 pattern과 같은 알파벳).
_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_EPOCH_MS = 1_577_836_800_000  # 2020-01-01 UTC — hypersistence TSID 기준 epoch
_MASK64 = (1 << 64) - 1

# ponytail: 단일 인스턴스 전제입니다 (InProcessApprovalRegistry와 같은 가정). 인스턴스가 둘
# 이상이면 프로세스 간 단조성은 깨지지만, approvalId는 (chatId, approvalId)로 격리돼 다른
# 인스턴스의 chat 승인과는 애초에 섞이지 않습니다.
_lock = threading.Lock()
_last = 0

__all__ = ["tsid"]


def tsid() -> str:
    """13자 Crockford Base32 TSID를 발급합니다. 직전 값보다 항상 큰 값입니다."""
    global _last
    candidate = ((int(time.time() * 1000) - _EPOCH_MS) << 22 | secrets.randbits(22)) & _MASK64
    with _lock:
        value = _last = max(candidate, _last + 1)
    return "".join(_ALPHABET[(value >> (5 * i)) & 0x1F] for i in range(12, -1, -1))
