"""실험이 제품과 같은 조건으로 돌았는지 조건마다 판정합니다.

**조립은 제품 빌더를 그대로 씁니다**(`benchmarks/assembly.py`·`benchmarks/chat/run.py`). 그래서 실험과
제품이 갈릴 수 있는 자리는 주입한 정책과 프롬프트이고, 그 둘을 배포와 대조합니다. 조건이
덮어쓰기를 선언했으면 차이가 있어도 되고, 선언하지 않았는데 차이가 있으면 그 조건은 "동작 같음"이
아닙니다.
"""

from collections.abc import Mapping

from benchmarks.experiment.manifest import policy_hash, prompt_hashes
from benchmarks.experiment.overrides import apply_overrides
from heymoa.infrastructure.policies.loading import Policies

__all__ = ["DECLARED", "SAME", "correspondence_of"]

SAME = "동작 같음"
DECLARED = "선언된 차이"


def correspondence_of(
    overrides: Mapping[str, Mapping[str, object]],
    applied: Mapping[str, Policies],
    deployed: Policies,
) -> dict[str, str]:
    """조건마다 배포와 어떻게 다른지입니다.

    **선언된 차이는 선언한 덮어쓰기를 배포에 적용한 값과 실제 주입값이 같을 때만입니다.** 선언이 있는지만
    보면 선언 밖에서 바뀐 정책이나 프롬프트까지 선언된 것으로 셉니다.

    Args:
        overrides: 조건마다 선언한 덮어쓰기입니다.
        applied: 조건마다 실제로 주입한 정책입니다.
        deployed: 패키지에 담긴 배포 정책입니다.
    """
    verdicts = {}
    for name, policy in applied.items():
        declared = overrides.get(name) or {}
        if not _differences(policy, deployed):
            verdicts[name] = SAME
            continue
        expected = apply_overrides(deployed, declared) if declared else deployed
        outside = _differences(policy, expected)
        verdicts[name] = DECLARED if not outside else f"선언 안 된 차이: {'·'.join(outside)}"
    return verdicts


def _differences(policy: Policies, reference: Policies) -> list[str]:
    return [
        label
        for label, same in (
            ("정책", policy_hash(policy) == policy_hash(reference)),
            (
                "프롬프트",
                prompt_hashes(policy.prompt_fallbacks) == prompt_hashes(reference.prompt_fallbacks),
            ),
        )
        if not same
    ]
