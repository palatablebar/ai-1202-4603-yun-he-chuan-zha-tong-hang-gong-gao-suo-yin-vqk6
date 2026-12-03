from dataclasses import dataclass, field
from typing import Any, Dict


@dataclass(frozen=True)
class LockNoticeTelemetryPoint:
    lock_id: str
    brt_obs_val: float
    brt_obs_unit: str
    brt_schema_ver: str
    brt_sampled_at: str
    brt_arrived_at: str
    brt_exp_arm: str = ""
    brt_arm_impr: int = 0
    brt_arm_fail: int = 0

    def serialize_brt_point(self) -> Dict[str, Any]:
        return {
            "lock_id": self.lock_id,
            "raw_value": self.brt_obs_val,
            "unit": self.brt_obs_unit,
            "schema_ver": self.brt_schema_ver,
            "sampled_at": self.brt_sampled_at,
            "ingested_at": self.brt_arrived_at,
            "arm": self.brt_exp_arm,
            "exposures": self.brt_arm_impr,
            "failures": self.brt_arm_fail,
        }


@dataclass(frozen=True)
class LockNoticeResolvedSignal:
    lock_id: str
    brt_canon_val: float
    brt_obs_unit: str
    brt_zscore: float
    brt_src_kind: str
    brt_schema_ver: str
    brt_fb_reason: str = ""
    brt_decay: float = 1.0

    def serialize_brt_signal(self) -> Dict[str, Any]:
        return {
            "lock_id": self.lock_id,
            "canonical_value": round(self.brt_canon_val, 6),
            "unit": self.brt_obs_unit,
            "z_score": round(self.brt_zscore, 6),
            "source_kind": self.brt_src_kind,
            "schema_ver": self.brt_schema_ver,
            "fallback_reason": self.brt_fb_reason,
            "decay_factor": round(self.brt_decay, 6),
        }


@dataclass(frozen=True)
class LockNoticeGuardrailSummary:
    brt_ctrl_n: int = 0
    brt_trt_n: int = 0
    brt_trt_fail: int = 0
    brt_chi2: float = 0.0
    brt_fail_rate: float = 0.0
    brt_breached: bool = False
    brt_breach_msg: str = ""

    def serialize_brt_guardrail(self) -> Dict[str, Any]:
        return {
            "control_exposures": self.brt_ctrl_n,
            "treatment_exposures": self.brt_trt_n,
            "treatment_failures": self.brt_trt_fail,
            "srm_chi2": round(self.brt_chi2, 6),
            "failure_rate": round(self.brt_fail_rate, 6),
            "breached": self.brt_breached,
            "breach_reason": self.brt_breach_msg,
        }


@dataclass(frozen=True)
class LockNoticeSignalBundle:
    brt_tel_gen: int
    brt_active_schema: str
    brt_signals: Dict[str, LockNoticeResolvedSignal] = field(default_factory=dict)
    brt_guardrail: LockNoticeGuardrailSummary = field(default_factory=LockNoticeGuardrailSummary)

    def serialize_brt_bundle(self) -> Dict[str, Any]:
        return {
            "telemetry_generation": self.brt_tel_gen,
            "active_schema": self.brt_active_schema,
            "signals": {k: v.serialize_brt_signal() for k, v in sorted(self.brt_signals.items())},
            "guardrail": self.brt_guardrail.serialize_brt_guardrail(),
        }
