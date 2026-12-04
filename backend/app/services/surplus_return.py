"""据实退余申请服务：经办人提交退余后必须选择保管位置（交库房 / 工位保管）。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services import material_flow as flow


class SurplusReturnService(BaseModuleService):
    MODULE = "surplus_return"
    ENTITY = "退余申请"
    LIST_FIELDS = [
        "退余单号", "批次号", "材料名称", "退余份数", "申请经办人", "申请日期",
        "退余依据", "保管位置选择", "交接状态", "库房签收人", "回执号", "备注说明",
    ]
    REQUIRED_FIELDS = ["退余单号", "批次号", "退余份数"]
    STATUS_ORDER = ["已提交待定位", "已交库签收", "工位留存", "已完结"]
    ACTION_RULES = {}

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        try:
            if action == "选择交库房":
                return flow.choose_return_location(entry_id, "交库房")
            if action == "选择工位保管":
                return flow.choose_return_location(entry_id, "工位保管")
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围（可用：选择交库房、选择工位保管）"
        except flow.FlowError as exc:
            return None, str(exc)
