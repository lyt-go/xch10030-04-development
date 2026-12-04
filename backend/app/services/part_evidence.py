"""部位检测证据服务：分析员按文物部位登记的检测证据，冲突组用于待判核对。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class PartEvidenceService(BaseModuleService):
    MODULE = "part_evidence"
    ENTITY = "部位检测证据"
    LIST_FIELDS = [
        "证据编号", "文物编号", "文物名称", "部位", "检测方法", "结果结论",
        "结论方向", "分析员", "出具日期", "冲突组", "复核状态", "关联分析报告", "备注说明",
    ]
    REQUIRED_FIELDS = ["证据编号", "文物名称", "部位", "结果结论"]
    STATUS_ORDER = ["待生效", "生效", "已撤销"]
    ACTION_RULES = {"证据生效": "生效", "撤销证据": "已撤销"}
    NEGATIVE_ACTIONS = ["撤销证据"]
