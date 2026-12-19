"""Two-stage safety gate.

Stage 1 is deterministic local rules: cheap, always on, cannot be talked out
of by a prompt injection. Stage 2 is an optional model judgement for semantic
risk. The final decision always goes through the local gate.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .models import Action, RiskLevel, UIFrame

SENSITIVE_NAME_TOKENS = ("password", "密码", "pin", "cvv", "信用卡", "验证码", "otp")
IRREVERSIBLE_TOKENS = ("delete", "删除", "卸载", "uninstall", "清空", "erase", "wipe", "格式化")
PAYMENT_TOKENS = ("pay", "支付", "付款", "购买", "buy", "purchase", "转账", "transfer", "订单", "checkout")
EXTERNAL_TOKENS = ("send", "发送", "发送邮件", "发布", "post", "tweet", "提交", "submit", "分享", "share")


@dataclass
class SafetyDecision:
    allow: bool
    risk: RiskLevel
    reason: str
    needs_confirmation: bool
    stage: str = "local-rules"

    def to_dict(self) -> dict:
        return {
            "allow": self.allow,
            "risk": int(self.risk),
            "reason": self.reason,
            "needs_confirmation": self.needs_confirmation,
            "stage": self.stage,
        }


class SafetyGate:
    def __init__(self, confirm_external: bool = True, confirm_payment: bool = True):
        self.confirm_external = confirm_external
        self.confirm_payment = confirm_payment

    def check(self, action: Action, frame: UIFrame) -> SafetyDecision:
        text_blob = " ".join(
            [action.text, action.reason, action.op, action.app, action.key, str(action.target or "")]
        ).lower()

        target = action.target or {}
        target_id = str(target.get("id", "")).lower()
        element = frame.by_id(target_id) if target_id else None

        # Never type into a password / credential field, even if asked.
        if element and element.password:
            return SafetyDecision(False, RiskLevel.R4_IRREVERSIBLE, "credential field is excluded", False)

        if any(tok in text_blob for tok in SENSITIVE_NAME_TOKENS):
            return SafetyDecision(False, RiskLevel.R4_IRREVERSIBLE, "credential-related operation", False)

        if any(tok in text_blob for tok in IRREVERSIBLE_TOKENS):
            return SafetyDecision(
                True, RiskLevel.R4_IRREVERSIBLE,
                "irreversible operation requires explicit confirmation", True,
            )

        if any(tok in text_blob for tok in PAYMENT_TOKENS):
            return SafetyDecision(
                self.confirm_payment, RiskLevel.R4_IRREVERSIBLE,
                "payment / purchase requires explicit confirmation", self.confirm_payment,
            )

        if any(tok in text_blob for tok in EXTERNAL_TOKENS):
            return SafetyDecision(
                self.confirm_external, RiskLevel.R3_EXTERNAL,
                "external side effect requires explicit confirmation", self.confirm_external,
            )

        if action.op in ("wait_for", "done"):
            return SafetyDecision(True, RiskLevel.R0_READ, "read-only operation", False)

        if action.op in ("click", "type", "press", "scroll", "swipe"):
            return SafetyDecision(True, RiskLevel.R1_REVERSIBLE, "reversible UI operation", False)

        if action.op == "open_app":
            return SafetyDecision(True, RiskLevel.R1_REVERSIBLE, "open application", False)

        return SafetyDecision(False, RiskLevel.R2_IMPACTFUL, "unclassified operation denied", False)

    def confirm(self, decision: SafetyDecision, approved: bool) -> SafetyDecision:
        if not decision.needs_confirmation:
            return decision
        if approved:
            return SafetyDecision(
                True, decision.risk, "user approved", False, stage="user-confirmation"
            )
        return SafetyDecision(
            False, decision.risk, "user denied", False, stage="user-confirmation"
        )
