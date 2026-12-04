"""用料申请服务：材料分析复测借料与已核准方案领料，按规程分流并做双领防护。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services import material_flow as flow


class MaterialRequestService(BaseModuleService):
    MODULE = "material_request"
    ENTITY = "用料申请"
    LIST_FIELDS = [
        "申请单号", "申请类型", "申请方", "关联文物/方案", "关联部位/任务",
        "批次要求", "申请份数", "申请日期", "申请事由", "处置方式", "处置状态",
        "发放批次", "回执号", "经办处理人", "备注说明",
    ]
    REQUIRED_FIELDS = ["申请单号", "申请类型", "申请方", "申请份数"]
    STATUS_ORDER = ["已提交", "办理中", "已发放新样", "已核发", "已回执", "已驳回"]
    ACTION_RULES = {}

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        try:
            if action == "办理复测借料":
                return flow.process_retest_borrow(entry_id)
            if action == "核发余料":
                return flow.allocate_surplus(entry_id)
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围（可用：办理复测借料、核发余料）"
        except flow.FlowError as exc:
            return None, str(exc)
