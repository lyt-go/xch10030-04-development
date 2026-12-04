"""物料流水服务：批次收发核销的不可变记账明细，由流程引擎追加。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class MaterialTxnService(BaseModuleService):
    MODULE = "material_txn"
    ENTITY = "物料流水"
    LIST_FIELDS = [
        "流水号", "批次号", "业务类型", "份数变动", "交接份数", "结存后份数",
        "关联单据", "对方单位/人员", "操作人", "操作时间", "备注说明",
    ]
    REQUIRED_FIELDS = ["流水号", "批次号", "业务类型"]
    STATUS_ORDER = ["已记账"]
    ACTION_RULES = {}
    NEGATIVE_ACTIONS = []
