"""用料回执服务：退余交接、余料领用、等效新样发放的可执行凭证。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class MaterialReceiptService(BaseModuleService):
    MODULE = "material_receipt"
    ENTITY = "用料回执"
    LIST_FIELDS = [
        "回执号", "回执类型", "关联单号", "批次号", "物料名称", "份数",
        "发出方", "接收方", "签发人", "签发日期", "回执状态", "执行内容", "备注说明",
    ]
    REQUIRED_FIELDS = ["回执号", "回执类型", "关联单号"]
    STATUS_ORDER = ["已签发", "已签收", "已执行"]
    ACTION_RULES = {"确认签收": "已签收", "回执执行": "已执行"}
    NEGATIVE_ACTIONS = []
