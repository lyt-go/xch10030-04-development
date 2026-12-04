"""用料核准单服务：新增规则的核心入口——分析员按部位签出，按单核销。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services import material_flow as flow


class MaterialApprovalService(BaseModuleService):
    MODULE = "material_approval"
    ENTITY = "用料核准单"
    LIST_FIELDS = [
        "核准单号", "文物编号", "文物名称", "部位", "关联方案", "关联实施记录",
        "材料批次", "材料名称", "核准份数", "单位", "签出分析员", "签出日期",
        "核准依据", "覆盖工序", "核销份数", "核销状态", "备注说明",
    ]
    REQUIRED_FIELDS = ["核准单号", "文物名称", "部位", "材料批次", "核准份数"]
    STATUS_ORDER = ["待签出", "已签出", "核销中", "已核销", "已作废"]
    ACTION_RULES = {}  # 动作由本服务按新规则分派到跨模块流程引擎

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        try:
            if action == "分析员签出":
                return flow.sign_approval(entry_id)
            if action == "核销用料":
                return flow.write_off_approval(entry_id)
            if action == "核准回查":
                ap = self.get_entry(entry_id)
                if ap is None:
                    return None, f"{self.ENTITY} {entry_id} 不存在"
                trace = flow.trace_approval(str(ap.get("核准单号")))
                return ap, trace["回查结论"] if trace else "未找到回查链路"
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围（可用：分析员签出、核销用料、核准回查）"
        except flow.FlowError as exc:
            return None, str(exc)
