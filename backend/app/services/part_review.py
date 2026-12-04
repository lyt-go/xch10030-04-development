"""部位成分复核单服务：同一部位相反证据并存时给出可核对的待判结果。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class PartReviewService(BaseModuleService):
    MODULE = "part_review"
    ENTITY = "部位成分复核单"
    LIST_FIELDS = [
        "复核单号", "文物", "部位", "冲突组", "关联证据", "待判结果",
        "复核负责人", "发起日期", "复测安排", "备注说明",
    ]
    REQUIRED_FIELDS = ["复核单号", "文物", "部位", "待判结果"]
    STATUS_ORDER = ["待判", "复核中", "已裁定采信原结论", "已裁定采信新证据", "已结案"]
    ACTION_RULES = {
        "受理复测": "复核中",
        "裁定采信原结论": "已裁定采信原结论",
        "裁定采信新证据": "已裁定采信新证据",
        "复核结案": "已结案",
    }
    NEGATIVE_ACTIONS = []
