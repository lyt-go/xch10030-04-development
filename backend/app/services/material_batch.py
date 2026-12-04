"""试剂批次台账服务：按「份」记录接收、核销、领出与结存（写操作由流程引擎驱动）。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class MaterialBatchService(BaseModuleService):
    MODULE = "material_batch"
    ENTITY = "试剂批次台账"
    LIST_FIELDS = [
        "批次号", "材料名称", "规格单位", "入库份数", "已核销份数", "已领出份数",
        "退余份数", "当前结存份数", "保管位置", "接收工位", "接收日期", "备注说明",
    ]
    REQUIRED_FIELDS = ["批次号", "材料名称", "入库份数"]
    STATUS_ORDER = ["已接收", "核销中", "退余交接中", "已处置完结", "已封存"]
    ACTION_RULES = {"批次封存": "已封存"}
    NEGATIVE_ACTIONS = []
