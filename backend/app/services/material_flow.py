"""用料核准跨模块流程引擎（新增规则：分析员按文物部位签出用料核准单）。

规则要点（与任务约定一一对应）：
1. 用料核准单按「文物 + 部位」签出，只放行它所覆盖的部位与工序；
2. 同一部位存在两份均生效且结论相反的检测证据时，部位成分复核必须给出
   可核对的「待判」结果，该部位不得签出用料核准单，已开工部位的当次
   核准依据不受晚到检测影响；
3. 试剂批次按「份」记账：接收 → 按核准单核销 → 余量退余定位
   （工位保管 / 交库房）→ 申请领用；
4. 四份余量只能被一笔申请实际领用（双领防护），另一笔按规程续办：
   复测借料允许取「等效新样」，从等效新批发放，不占用本批余量；
5. 每笔处置都生成可执行回执（退余交接 / 余料领用 / 等效新样发放）。

所有写函数都在资源动作接口开启的 ``store.edit`` 事务内被调用；
跨模块写入复用当前事务连接，保证一次动作内多个模块的落库原子性。
"""
from __future__ import annotations

import json
from typing import Any

from app.store import store

# ── 场景固定标识 ────────────────────────────────────────────────────
ARTIFACT_ID = "ARTI-0001"
ARTIFACT_NAME = "青铜鼎"
DING_FU = "鼎腹"
DING_ZU = "鼎足"
CONFLICT_GROUP = "CF-DING-FU-2026-01"
REVIEW_FU_NO = "PR-QTDF-2026-001"
APPROVAL_DZ_NO = "YLHZ-QTDZ-2026-001"
BATCH_MAIN = "RC-BTA-20260920"   # 同批试剂：入库10份，鼎足核销6份，余4份
BATCH_EQ = "RC-EQ-20261204"      # 等效新批：复测可取等效新样
RETURN_NO = "SR-20261204-01"
REQUEST_RETEST_NO = "REQ-CX-20261204-01"
REQUEST_PLAN_NO = "REQ-PL-20261204-02"
RECEIPT_RETURN = "RCP-TY-20261204-01"
RECEIPT_RETEST = "RCP-CX-20261204-01"
RECEIPT_PLAN = "RCP-PL-20261204-02"
SCENARIO_DATE = "2026-12-04"

MODULE_EVIDENCE = "part_evidence"
MODULE_REVIEW = "part_review"
MODULE_APPROVAL = "material_approval"
MODULE_BATCH = "material_batch"
MODULE_TXN = "material_txn"
MODULE_RETURN = "surplus_return"
MODULE_REQUEST = "material_request"
MODULE_RECEIPT = "material_receipt"
MODULE_PROCESS = "restore_process"
MODULE_ANALYSIS = "material_analysis"


class FlowError(Exception):
    """业务规则拒绝：消息直接回给操作人。"""


# ── 事务与读写辅助 ──────────────────────────────────────────────────

def _active_db():
    active = store.active.get()
    return active[0] if active else None


def _rows(module: str) -> list[dict[str, Any]]:
    return list(store.rows(module))


def _find(module: str, entry_id: int) -> dict[str, Any] | None:
    return store.find(module, entry_id)


def _find_by(module: str, field: str, value: str) -> dict[str, Any] | None:
    return next((r for r in store.rows(module) if str(r.get(field, "")) == str(value)), None)


def _save(module: str, rows: list[dict[str, Any]]) -> None:
    """把模块整表写回当前事务连接（外层 edit 的最终 UPDATE 不涉及本模块时安全）。"""
    db = _active_db()
    if db is None:  # 仅防御：写函数必须经由动作接口的事务
        with store.edit(module):
            return
    db.execute(
        "UPDATE modules SET records=? WHERE name=?",
        (json.dumps(rows, ensure_ascii=False), module),
    )


def _new_id(rows: list[dict[str, Any]]) -> int:
    return max((int(r.get("id", 0)) for r in rows), default=0) + 1


def _append_record(module: str, record: dict[str, Any]) -> dict[str, Any]:
    rows = _rows(module)
    record["id"] = _new_id(rows)
    record.setdefault("pending", False)
    record.setdefault("abnormal", False)
    record.setdefault("status", "已记账")
    rows.append(record)
    _save(module, rows)
    return record


def _next_txn_no(txns: list[dict[str, Any]]) -> str:
    seq = len(txns) + 1
    return f"TXN-20261204-{seq:03d}"


def _add_txn(
    *,
    batch_no: str,
    biz_type: str,
    signed_qty: int,
    balance_after: int,
    related: str,
    counterpart: str,
    operator: str,
    note: str,
    handover_qty: int = 0,
    txn_no: str | None = None,
    ts: str = f"{SCENARIO_DATE} 10:00",
) -> dict[str, Any]:
    txns = _rows(MODULE_TXN)
    no = txn_no or _next_txn_no(txns)
    return _append_record(MODULE_TXN, {
        "status": "已记账",
        "pending": False,
        "abnormal": False,
        "流水号": no,
        "批次号": batch_no,
        "业务类型": biz_type,
        "份数变动": signed_qty,
        "交接份数": handover_qty,
        "结存后份数": balance_after,
        "关联单据": related,
        "对方单位/人员": counterpart,
        "操作人": operator,
        "操作时间": ts,
        "备注说明": note,
    })


def _add_receipt(
    *,
    receipt_no: str,
    receipt_type: str,
    related_no: str,
    batch_no: str,
    material: str,
    qty: int,
    sender: str,
    receiver: str,
    issuer: str,
    content: str,
) -> dict[str, Any]:
    return _append_record(MODULE_RECEIPT, {
        "status": "已签发",
        "pending": False,
        "abnormal": False,
        "回执号": receipt_no,
        "回执类型": receipt_type,
        "关联单号": related_no,
        "批次号": batch_no,
        "物料名称": material,
        "份数": qty,
        "发出方": sender,
        "接收方": receiver,
        "签发人": issuer,
        "签发日期": SCENARIO_DATE,
        "回执状态": "已签发·可执行",
        "执行内容": content,
        "备注说明": "本回执为跨模块流程的可执行凭证，凭回执办理实物领取/交接。",
    })


def _batch(batch_no: str) -> dict[str, Any]:
    batch = _find_by(MODULE_BATCH, "批次号", batch_no)
    if batch is None:
        raise FlowError(f"试剂批次 {batch_no} 不存在")
    return batch


def _set_batch(batch: dict[str, Any], **changes: Any) -> None:
    # 注意：batch 可能来自早先一次 JSON 解析出的列表，直接改它不会影响后续重读的行；
    # 因此在当前事务的最新行列表中按 id/批次号定位目标行再更新并整表写回。
    rows = _rows(MODULE_BATCH)
    target = next(
        (r for r in rows if r.get("id") == batch.get("id") or r.get("批次号") == batch.get("批次号")),
        None,
    )
    if target is None:
        target = batch
        rows.append(target)
    target.update(changes)
    batch.update(changes)
    _save(MODULE_BATCH, rows)


# ── 规则校验：部位待判拦截 ─────────────────────────────────────────

def part_pending_judgment(artifact: str, part: str) -> dict[str, Any] | None:
    """返回该文物+部位上处于待判/复核中的成分复核单（没有则 None）。"""
    for review in store.rows(MODULE_REVIEW):
        if review.get("status") not in ("待判", "复核中"):
            continue
        if part not in str(review.get("部位", "")):
            continue
        target = str(review.get("文物", ""))
        if artifact and artifact not in target and ARTIFACT_NAME not in target and ARTIFACT_ID not in target:
            continue
        return review
    return None


def conflicting_evidences(part: str) -> list[dict[str, Any]]:
    return [
        e for e in store.rows(MODULE_EVIDENCE)
        if e.get("部位") == part and e.get("status") == "生效"
    ]


def _ev_brief(e: dict[str, Any]) -> dict[str, Any]:
    return {
        "证据编号": e.get("证据编号"), "部位": e.get("部位"),
        "检测方法": e.get("检测方法"), "结果结论": e.get("结果结论"),
        "结论方向": e.get("结论方向"), "分析员": e.get("分析员"),
        "出具日期": e.get("出具日期"), "status": e.get("status"),
        "冲突组": e.get("冲突组"), "复核状态": e.get("复核状态"),
    }


# ── 动作：分析员签出用料核准单（含部位覆盖校验）──────────────────────

def sign_approval(entry_id: int) -> tuple[dict[str, Any] | None, str]:
    ap = _find(MODULE_APPROVAL, entry_id)
    if ap is None:
        return None, f"用料核准单 {entry_id} 不存在"
    if ap.get("status") != "待签出":
        raise FlowError(f"核准单 {ap.get('核准单号')} 当前状态为「{ap.get('status')}」，仅待签出单可签出")

    part = str(ap.get("部位", "")).strip()
    artifact = str(ap.get("文物名称", "")) + str(ap.get("文物编号", ""))
    review = part_pending_judgment(artifact, part)
    if review is not None:
        evs = conflicting_evidences(part)
        directions = "；".join(f"{e.get('证据编号')}（{e.get('分析员')}）：{e.get('结论方向')}" for e in evs)
        reason = (
            f"部位「{part}」存在两份均生效且结论相反的检测证据（冲突组 {review.get('冲突组')}），"
            f"成分复核单 {review.get('复核单号')} 仍为「待判」。按部位核准规则，样品结论只能放行它代表的部位，"
            f"未经覆盖的工序仍须等待：{directions}。因此不得签出 {part} 用料核准单，请先完成复核/复测裁定。"
        )
        # 把拦截原因留痕在待签出单上（动作返回 ok=false，事务仍提交留痕）。
        ap["签出拦截说明"] = reason
        ap["最近拦截日期"] = SCENARIO_DATE
        _save(MODULE_APPROVAL, _rows(MODULE_APPROVAL))
        raise FlowError(reason)

    ap["status"] = "已签出"
    ap["pending"] = False
    ap["签出日期"] = SCENARIO_DATE
    rows = _rows(MODULE_APPROVAL)
    _save(MODULE_APPROVAL, rows)
    return ap, f"用料核准单 {ap.get('核准单号')} 已由分析员 {ap.get('签出分析员')} 按「{part}」部位签出，覆盖工序：{ap.get('覆盖工序')}"


# ── 动作：鼎足核销六份（按当次核准单）并回查关联原开工记录 ────────────

def write_off_approval(entry_id: int) -> tuple[dict[str, Any] | None, str]:
    ap = _find(MODULE_APPROVAL, entry_id)
    if ap is None:
        return None, f"用料核准单 {entry_id} 不存在"
    no = ap.get("核准单号")
    if ap.get("status") == "已核销":
        raise FlowError(f"核准单 {no} 已完成核销（{ap.get('核销状态')}），不能重复核销")
    if ap.get("status") not in ("已签出", "核销中"):
        raise FlowError(f"核准单 {no} 状态为「{ap.get('status')}」，未签出不能核销用料")

    qty = int(ap.get("核准份数") or 0)
    if qty <= 0:
        raise FlowError(f"核准单 {no} 核准份数无效：{ap.get('核准份数')}")
    batch_no = ap.get("材料批次", BATCH_MAIN)
    batch = _batch(batch_no)
    balance = int(batch.get("当前结存份数") or 0)
    if balance < qty:
        raise FlowError(f"批次 {batch_no} 当前结存 {balance} 份，不足核销 {qty} 份")

    balance_after = balance - qty
    txn = _add_txn(
        batch_no=batch_no,
        biz_type=f"{ap.get('部位')}用料核销（按核准单）",
        signed_qty=-qty,
        balance_after=balance_after,
        related=f"核准单 {no}；实施记录 restore_process#1",
        counterpart=f"{ARTIFACT_NAME}{ap.get('部位')}修复工位（操作人徐志强）",
        operator="周衡（工位物料经办）核销",
        ts=f"{SCENARIO_DATE} 09:40",
        note=(
            f"鼎足工序2026-09-20实际耗用{qty}份，现按分析员当次签出的部位核准单 {no} 据实核销；"
            "核销只对应鼎足部位，不涉及待判的鼎腹。"
        ),
    )

    ap["status"] = "已核销"
    ap["pending"] = False
    ap["核销份数"] = qty
    ap["核销状态"] = f"已核销 {qty} 份（流水 {txn['流水号']}，{SCENARIO_DATE}）"
    ap["核销流水号"] = txn["流水号"]
    rows = _rows(MODULE_APPROVAL)
    _save(MODULE_APPROVAL, rows)

    _set_batch(
        batch,
        已核销份数=int(batch.get("已核销份数") or 0) + qty,
        当前结存份数=balance_after,
        status="退余交接中",
        批次状态="退余交接中",
    )

    # 回查锚点：把当次核准依据写回原开工实施记录 restore_process#1。
    # 晚到的鼎腹证据（2026-12-03）只属于鼎腹冲突组，不得改写这条 2026-09-20 的开工记录。
    process_rows = _rows(MODULE_PROCESS)
    linked = None
    for proc in process_rows:
        if str(proc.get("id")) == "1" or "青铜鼎" in str(proc.get("关联方案", "")):
            proc["用料核准单号"] = no
            proc["核准部位"] = ap.get("部位")
            proc["当次核准依据"] = (
                f"本记录为{ARTIFACT_NAME}{ap.get('部位')}工序，2026-09-20开工当次凭分析员"
                f"{ap.get('签出分析员')}于{ap.get('签出日期')}按{ap.get('部位')}签出的用料核准单 {no} 领料；"
                f"核准依据证据 {_evidence_no_for(ap.get('部位'))}。晚到检测 PE-DF-02（2026-12-03，鼎腹）"
                "与本鼎足开工无关，不构成另一次审批，亦不改变本依据。"
            )
            proc["核销流水号"] = txn["流水号"]
            linked = proc
            break
    _save(MODULE_PROCESS, process_rows)

    msg = (
        f"{ap.get('部位')} {qty} 份已按核准单 {no} 核销（流水 {txn['流水号']}）；"
        f"批次 {batch_no} 结存 {balance_after} 份（即四份余量）。"
        f"原开工记录 restore_process#1（2026-09-20）已回查关联 {no}。"
    )
    return ap, msg


def _evidence_no_for(part: str) -> str:
    ev = next((e for e in store.rows(MODULE_EVIDENCE) if e.get("部位") == part and e.get("复核状态") != "待判"), None)
    return str(ev.get("证据编号", "")) if ev else ""


# ── 动作：经办人选择余料保管位置（据实退余的缺失决策）──────────────────

def choose_return_location(entry_id: int, location: str) -> tuple[dict[str, Any] | None, str]:
    ret = _find(MODULE_RETURN, entry_id)
    if ret is None:
        return None, f"退余申请 {entry_id} 不存在"
    if str(ret.get("保管位置选择") or "").strip():
        raise FlowError(f"退余单 {ret.get('退余单号')} 已选择「{ret.get('保管位置选择')}」，保管位置不可重复选择")
    qty = int(ret.get("退余份数") or 0)
    batch_no = ret.get("批次号", BATCH_MAIN)
    batch = _batch(batch_no)
    if int(batch.get("当前结存份数") or 0) != qty:
        raise FlowError(
            f"批次 {batch_no} 当前结存 {batch.get('当前结存份数')} 份与退余申请 {qty} 份不一致，"
            "请先完成鼎足核销"
        )

    if location == "交库房":
        receipt_no = RECEIPT_RETURN
        txn = _add_txn(
            batch_no=batch_no,
            biz_type="据实退余交接（工位→库房）",
            signed_qty=0,
            handover_qty=qty,
            balance_after=qty,
            related=f"退余单 {ret.get('退余单号')}；回执 {receipt_no}",
            counterpart="青铜修复工位（周衡）→ 文保材料库房（孙岚）",
            operator="周衡（经办）、孙岚（库管签收）",
            ts=f"{SCENARIO_DATE} 10:05",
            note=f"经办人选择「交库房」，{qty}份余量据实退库入架，位置：文保材料库房-BTA架-02。",
        )
        _add_receipt(
            receipt_no=receipt_no,
            receipt_type="退余交接回执",
            related_no=ret.get("退余单号", RETURN_NO),
            batch_no=batch_no,
            material=ret.get("材料名称", "BTA 5%乙醇保护试剂"),
            qty=qty,
            sender="青铜鼎修复工位（物料经办 周衡）",
            receiver="文保材料库房（库管员 孙岚）",
            issuer="孙岚（库管员）",
            content=(
                f"兹收到 {ret.get('退余单号')} 项下据实退余的 {ret.get('材料名称')} 余量 {qty} 份"
                f"（批次 {batch_no}，即鼎足核销6份后的全部余量），已入架文保材料库房-BTA架-02。"
                "本回执可执行：后续领用须凭已核准方案的用料申请与本回执办理，四份不得重复发放。"
            ),
        )
        ret["保管位置选择"] = "交库房（文保材料库房-BTA架-02）"
        ret["交接状态"] = "已交库签收"
        ret["库房签收人"] = "孙岚（库管员）"
        ret["回执号"] = receipt_no
        ret["status"] = "已交库签收"
        ret["pending"] = False
        _save(MODULE_RETURN, _rows(MODULE_RETURN))
        _set_batch(
            batch,
            保管位置="文保材料库房-BTA架-02（退余入架）",
            退余份数=qty,
            status="退余交接中",
        )
        return ret, f"退余单 {ret.get('退余单号')} 已选择「交库房」：{qty} 份余量由库房签收，回执 {receipt_no} 已签发，可凭以办理后续领用。"

    if location == "工位保管":
        receipt_no = "RCP-TY-20261204-GW"
        _add_txn(
            batch_no=batch_no,
            biz_type="余量工位留存",
            signed_qty=0,
            handover_qty=qty,
            balance_after=qty,
            related=f"退余单 {ret.get('退余单号')}；回执 {receipt_no}",
            counterpart="青铜鼎修复工位材料柜（周衡）",
            operator="周衡（物料经办）",
            ts=f"{SCENARIO_DATE} 10:05",
            note=f"按规程余量{qty}份由工位保管，未交库房；对外领用仍须凭申请单交接。",
        )
        _add_receipt(
            receipt_no=receipt_no,
            receipt_type="工位保管留存回执",
            related_no=ret.get("退余单号", RETURN_NO),
            batch_no=batch_no,
            material=ret.get("材料名称", "BTA 5%乙醇保护试剂"),
            qty=qty,
            sender="青铜修复工位（周衡）",
            receiver="青铜修复工位材料柜",
            issuer="周衡（物料经办）",
            content=f"{qty} 份余量按规程由工位保管于青铜修复工位材料柜；处置/领用须另办交接回执。",
        )
        ret["保管位置选择"] = "工位保管（青铜修复工位材料柜）"
        ret["交接状态"] = "工位留存"
        ret["回执号"] = receipt_no
        ret["status"] = "工位留存"
        ret["pending"] = False
        _save(MODULE_RETURN, _rows(MODULE_RETURN))
        _set_batch(batch, 保管位置="青铜修复工位材料柜（工位保管）", 退余份数=qty, status="退余交接中")
        return ret, f"退余单 {ret.get('退余单号')} 已选择「工位保管」：{qty} 份余量留存工位，回执 {receipt_no} 已签发。"

    raise FlowError(f"未知保管位置选项：{location}（仅支持：交库房 / 工位保管）")


# ── 动作：材料分析复测借料的后续——发等效新样，不占用四份余料 ────────────

def process_retest_borrow(entry_id: int) -> tuple[dict[str, Any] | None, str]:
    req = _find(MODULE_REQUEST, entry_id)
    if req is None:
        return None, f"用料申请 {entry_id} 不存在"
    if req.get("申请类型") != "复测借料":
        raise FlowError(f"申请单 {req.get('申请单号')} 类型为「{req.get('申请类型')}」，「办理复测借料」仅适用于复测借料请求")
    if str(req.get("回执号") or "").strip():
        raise FlowError(f"复测借料单 {req.get('申请单号')} 已办理（回执 {req.get('回执号')}），请勿重复发放")

    qty = int(req.get("申请份数") or 0)
    eq_batch = _batch(BATCH_EQ)
    eq_balance = int(eq_batch.get("当前结存份数") or 0)
    if eq_balance < qty:
        raise FlowError(f"等效新批 {BATCH_EQ} 结存 {eq_balance} 份，不足发放复测新样 {qty} 份")
    balance_after = eq_balance - qty

    txn = _add_txn(
        batch_no=BATCH_EQ,
        biz_type="等效新样发放（复测借料后续）",
        signed_qty=-qty,
        balance_after=balance_after,
        related=f"复测借料 {req.get('申请单号')}；回执 {RECEIPT_RETEST}；复核单 {REVIEW_FU_NO}",
        counterpart="材料分析室（陈思颖）",
        operator="孙岚（库房发放）、陈思颖（领用）",
        ts=f"{SCENARIO_DATE} 10:20",
        note=(
            "规程允许复测取等效的新样：本次从等效新批 RC-EQ-20261204 发放，"
            f"不触碰同批余量 {BATCH_MAIN} 的四份退余。"
        ),
    )
    _add_receipt(
        receipt_no=RECEIPT_RETEST,
        receipt_type="复测借料回执（等效新样）",
        related_no=req.get("申请单号", REQUEST_RETEST_NO),
        batch_no=BATCH_EQ,
        material=eq_batch.get("材料名称", "BTA 5%乙醇保护试剂（等效新批）"),
        qty=qty,
        sender="文保材料库房（库管员 孙岚）",
        receiver="材料分析室（分析员 陈思颖）",
        issuer="孙岚（库管员）",
        content=(
            f"复测借料 {req.get('申请单号')} 后续办理：按规程「复测允许取等效的新样」，"
            f"自等效新批 {BATCH_EQ} 发放等效新样 {qty} 份（流水 {txn['流水号']}，新批结存 {balance_after} 份）。"
            "凭本回执领取后用于青铜鼎鼎腹冲突证据（CF-DING-FU-2026-01）复测；"
            f"复测结果回填部位复核单 {REVIEW_FU_NO}，在「待判」解除前鼎腹仍不得签出用料核准单。"
            f"本笔未领用 {BATCH_MAIN} 的四份余料，该余料专供另一已核准方案领料申请处置。"
        ),
    )
    _set_batch(
        eq_batch,
        已领出份数=int(eq_batch.get("已领出份数") or 0) + qty,
        当前结存份数=balance_after,
    )

    req["处置方式"] = f"等效新样（新批 {BATCH_EQ}）"
    req["处置状态"] = "已发放·复测进行中"
    req["发放批次"] = BATCH_EQ
    req["回执号"] = RECEIPT_RETEST
    req["经办处理人"] = "孙岚（文保材料库房）"
    req["status"] = "已发放新样"
    req["pending"] = False
    _save(MODULE_REQUEST, _rows(MODULE_REQUEST))

    # 回写鼎腹复核单的复测安排，但保持「待判」——鼎腹依然等待复核。
    review_rows = _rows(MODULE_REVIEW)
    for rv in review_rows:
        if rv.get("复核单号") == REVIEW_FU_NO:
            rv["复测安排"] = (
                f"复测借料 {req.get('申请单号')} 已按规程改发等效新样 {qty} 份"
                f"（批次 {BATCH_EQ}，回执 {RECEIPT_RETEST}，流水 {txn['流水号']}）；"
                "复测进行中，待复测/裁定结论回填后再解除待判。"
            )
            rv["status"] = "待判"
            rv["pending"] = True
            break
    _save(MODULE_REVIEW, review_rows)

    return req, (
        f"材料分析复测借料 {req.get('申请单号')} 后续已办理：未占用本批四份余料，"
        f"改从等效新批 {BATCH_EQ} 发放等效新样 {qty} 份，可执行回执 {RECEIPT_RETEST} 已签发；"
        f"鼎腹复核单 {REVIEW_FU_NO} 维持「待判」。"
    )


# ── 动作：另一个已核准方案核发四份余料（双领防护核心）──────────────────

def allocate_surplus(entry_id: int) -> tuple[dict[str, Any] | None, str]:
    req = _find(MODULE_REQUEST, entry_id)
    if req is None:
        return None, f"用料申请 {entry_id} 不存在"
    no = req.get("申请单号")

    if req.get("申请类型") == "复测借料":
        # 规则分流：复测走等效新样；即使误对复测单执行余料核发，也必须拒绝。
        existing = _find_by(MODULE_REQUEST, "申请单号", REQUEST_RETEST_NO)
        hint = ""
        if existing and str(existing.get("回执号") or "").startswith("RCP-CX"):
            hint = f"该复测借料已按规程改发等效新样（回执 {existing.get('回执号')}，批次 {BATCH_EQ}）。"
        raise FlowError(
            f"复测借料单 {no} 不得领用 {BATCH_MAIN} 的四份余料：规程明确复测允许取等效的新样，"
            "余料应核发给另一已核准方案的领料申请。" + hint
        )

    if str(req.get("回执号") or "").strip():
        raise FlowError(f"领料申请 {no} 已核发（回执 {req.get('回执号')}），不能重复领用")
    if req.get("申请类型") != "方案领料":
        raise FlowError(f"申请单 {no} 类型为「{req.get('申请类型')}」，「核发余料」仅适用于方案领料")

    qty = int(req.get("申请份数") or 0)
    if qty != 4:
        raise FlowError(f"本场景余料为 4 份，申请数量 {qty} 与余量不符")

    ret = _find_by(MODULE_RETURN, "退余单号", RETURN_NO)
    if ret is None or str(ret.get("交接状态")) != "已交库签收":
        raise FlowError("四份余料尚未完成「据实退余 + 选择交库房」交接，不能核发领用")

    # 双领防护（最高优先）：检查本批余料是否已被任何申请领用（申请单 + 流水双重核对）。
    already = [
        r for r in store.rows(MODULE_REQUEST)
        if str(r.get("发放批次")) == BATCH_MAIN and str(r.get("回执号") or "").startswith("RCP-PL")
    ]
    already_txn = [
        t for t in store.rows(MODULE_TXN)
        if t.get("批次号") == BATCH_MAIN and "余料领用出库" in str(t.get("业务类型", ""))
    ]
    if already or already_txn:
        who = already[0].get("申请单号") if already else "（见流水）"
        raise FlowError(
            f"{BATCH_MAIN} 的四份余料已由申请单 {who} 实际领用，四份不能同时被两笔申请领用；"
            "本申请不得再次核发。"
        )

    batch = _batch(BATCH_MAIN)
    balance = int(batch.get("当前结存份数") or 0)
    if balance != qty:
        raise FlowError(f"批次 {BATCH_MAIN} 当前结存 {balance} 份，四份余料状态异常，停止核发")

    txn = _add_txn(
        batch_no=BATCH_MAIN,
        biz_type="余料领用出库（已核准方案领料）",
        signed_qty=-qty,
        balance_after=0,
        related=f"方案领料 {no}；回执 {RECEIPT_PLAN}",
        counterpart=str(req.get("申请方", "另一个已核准方案")),
        operator="孙岚（库房发料）、李春生（方案领料）",
        ts=f"{SCENARIO_DATE} 10:35",
        note=(
            f"凭已审批方案 restore_plan#4 与领料申请 {no} 核发鼎足核销后的全部退余 {qty} 份；"
            "核发后本批结存0，余量处置完结。材料分析复测借料已另走等效新样。"
        ),
    )
    _add_receipt(
        receipt_no=RECEIPT_PLAN,
        receipt_type="余料领用回执",
        related_no=no,
        batch_no=BATCH_MAIN,
        material=batch.get("材料名称", "BTA 5%乙醇保护试剂（同批分装）"),
        qty=qty,
        sender="文保材料库房（库管员 孙岚）",
        receiver=str(req.get("申请方", "另一个已核准方案")),
        issuer="孙岚（库管员）",
        content=(
            f"凭方案领料申请 {no}（申请方：{req.get('申请方')}，关联已审批方案 restore_plan#4），"
            f"今核发批次 {BATCH_MAIN} 的退余试剂 {qty} 份——即青铜鼎鼎足按 {APPROVAL_DZ_NO} "
            "核销6份后剩余的全部四份（流水 "
            f"{txn['流水号']}，核发后批次结存0）。凭本回执到文保材料库房-BTA架-02领取并按该已核准方案工序使用。"
            "本批余量仅此一笔领用，材料分析复测借料已改发等效新样（回执 "
            f"{RECEIPT_RETEST}），不存在双重领用。"
        ),
    )
    _set_batch(
        batch,
        已领出份数=int(batch.get("已领出份数") or 0) + qty,
        当前结存份数=0,
        status="已处置完结",
        批次状态="已处置完结",
    )

    req["处置方式"] = "本批四份余料（退余交库后核发）"
    req["处置状态"] = "已领取·回执可执行"
    req["发放批次"] = BATCH_MAIN
    req["回执号"] = RECEIPT_PLAN
    req["经办处理人"] = "孙岚（文保材料库房）"
    req["status"] = "已核发"
    req["pending"] = False
    _save(MODULE_REQUEST, _rows(MODULE_REQUEST))

    return req, (
        f"方案领料申请 {no} 已实际领取 {BATCH_MAIN} 四份余料（流水 {txn['流水号']}，批次结存0）；"
        f"可执行回执 {RECEIPT_PLAN} 已签发。双领校验通过：复测借料未占用本批余料。"
    )


# ── 查询：场景总览 / 部位结论 / 核准回查 ───────────────────────────────

def _approval_summary(ap: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": ap.get("id"),
        "核准单号": ap.get("核准单号"),
        "文物": f"{ap.get('文物名称')}（{ap.get('文物编号')}）",
        "部位": ap.get("部位"),
        "关联方案": ap.get("关联方案"),
        "关联实施记录": ap.get("关联实施记录"),
        "材料批次": ap.get("材料批次"),
        "材料名称": ap.get("材料名称"),
        "核准份数": ap.get("核准份数"),
        "单位": ap.get("单位"),
        "签出分析员": ap.get("签出分析员"),
        "签出日期": ap.get("签出日期"),
        "核准依据": ap.get("核准依据"),
        "覆盖工序": ap.get("覆盖工序"),
        "status": ap.get("status"),
        "核销份数": ap.get("核销份数"),
        "核销状态": ap.get("核销状态"),
        "核销流水号": ap.get("核销流水号"),
    }


def flow_state() -> dict[str, Any]:
    evidences = _rows(MODULE_EVIDENCE)
    reviews = _rows(MODULE_REVIEW)
    approvals = _rows(MODULE_APPROVAL)
    batches = _rows(MODULE_BATCH)
    txns = _rows(MODULE_TXN)
    returns = _rows(MODULE_RETURN)
    requests = _rows(MODULE_REQUEST)
    receipts = _rows(MODULE_RECEIPT)
    analyses = _rows(MODULE_ANALYSIS)
    processes = _rows(MODULE_PROCESS)

    def ev_brief(e: dict[str, Any]) -> dict[str, Any]:
        return _ev_brief(e)

    fu_review = next((r for r in reviews if r.get("复核单号") == REVIEW_FU_NO), None)
    dz_approval = next((a for a in approvals if a.get("核准单号") == APPROVAL_DZ_NO), None)
    fu_approvals = [a for a in approvals if a.get("部位") == DING_FU]
    dz_process = next((p for p in processes if str(p.get("id")) == "1"), None)
    retest_req = next((r for r in requests if r.get("申请单号") == REQUEST_RETEST_NO), None)
    plan_req = next((r for r in requests if r.get("申请单号") == REQUEST_PLAN_NO), None)
    retest_analysis = next((a for a in analyses if "复测" in str(a.get("分析样品", ""))), None)

    fu_evs = [ev_brief(e) for e in evidences if e.get("部位") == DING_FU]
    dz_evs = [ev_brief(e) for e in evidences if e.get("部位") == DING_ZU]

    surplus_allocated = None
    if plan_req and str(plan_req.get("发放批次")) == BATCH_MAIN and plan_req.get("回执号"):
        surplus_allocated = {
            "申请单号": plan_req.get("申请单号"),
            "申请方": plan_req.get("申请方"),
            "回执号": plan_req.get("回执号"),
            "份数": plan_req.get("申请份数"),
            "处置方式": plan_req.get("处置方式"),
        }
    retest_route = None
    if retest_req and retest_req.get("回执号"):
        retest_route = {
            "申请单号": retest_req.get("申请单号"),
            "处置方式": retest_req.get("处置方式"),
            "发放批次": retest_req.get("发放批次"),
            "回执号": retest_req.get("回执号"),
            "份数": retest_req.get("申请份数"),
        }

    batch_main = next((b for b in batches if b.get("批次号") == BATCH_MAIN), None)
    batch_eq = next((b for b in batches if b.get("批次号") == BATCH_EQ), None)

    state = {
        "场景": "青铜鼎（ARTI-0001）部位用料核准与四份余料处置",
        "数据日期": SCENARIO_DATE,
        "文物": {"藏品编号": ARTIFACT_ID, "藏品名称": ARTIFACT_NAME},
        "部位结论": [
            {
                "部位": DING_FU,
                "复核状态": fu_review.get("status") if fu_review else "无复核单",
                "复核单号": fu_review.get("复核单号") if fu_review else None,
                "冲突组": CONFLICT_GROUP,
                "待判结果": fu_review.get("待判结果") if fu_review else None,
                "关联证据": fu_evs,
                "相反证据均生效": len([e for e in fu_evs if e.get("status") == "生效"]) >= 2
                and len({e.get("结论方向") for e in fu_evs}) >= 2,
                "用料核准单": [_approval_summary(a) for a in fu_approvals],
                "是否放行": False,
                "说明": "鼎腹两份生效相反证据未裁定，复核单保持待判；无有效鼎腹核准单，相关工序继续等待。",
                "复测安排": fu_review.get("复测安排") if fu_review else "",
            },
            {
                "部位": DING_ZU,
                "复核状态": "已核准（依据 PE-DZ-01）",
                "关联证据": dz_evs,
                "用料核准单": [_approval_summary(dz_approval)] if dz_approval else [],
                "原开工回查": {
                    "实施记录id": dz_process.get("id") if dz_process else None,
                    "关联方案": dz_process.get("关联方案") if dz_process else None,
                    "操作步骤": dz_process.get("操作步骤") if dz_process else None,
                    "操作日期": dz_process.get("操作日期") if dz_process else None,
                    "操作人": dz_process.get("操作人") if dz_process else None,
                    "回查核准单号": dz_process.get("用料核准单号") if dz_process else None,
                    "当次核准依据": dz_process.get("当次核准依据") if dz_process else None,
                } if dz_process else None,
                "说明": "鼎足凭分析员按部位签出的 YLHZ-QTDZ-2026-001 开工并核销6份；晚到鼎腹检测不影响该依据。",
            },
        ],
        "批次台账": batches,
        "退余申请": returns,
        "用料申请": requests,
        "回执": receipts,
        "物料流水": txns,
        "材料分析复测任务": retest_analysis,
        "处置结论": {
            "鼎足核销": {
                "核准单号": APPROVAL_DZ_NO,
                "核销份数": int(dz_approval.get("核销份数") or 0) if dz_approval else 0,
                "核销流水号": dz_approval.get("核销流水号") if dz_approval else None,
            },
            "本批四份余料实际领取方": surplus_allocated,
            "复测借料续办路径": retest_route,
            "双领防护": {
                "余料批次": BATCH_MAIN,
                "余料结存": int(batch_main.get("当前结存份数") or 0) if batch_main else None,
                "余料领用流水数": len([t for t in txns if t.get("批次号") == BATCH_MAIN and "余料领用出库" in str(t.get("业务类型", ""))]),
                "复测是否占用余料": bool(retest_req and retest_req.get("发放批次") == BATCH_MAIN),
                "结论": "四份余料仅由方案领料 REQ-PL-20261204-02 领用一次；复测改走等效新批 RC-EQ-20261204。",
            },
            "等效新批结存": int(batch_eq.get("当前结存份数") or 0) if batch_eq else None,
        },
        "查询入口": {
            "总览": "/api/material-flow/state",
            "部位结论": "/api/material-flow/part-status?part=鼎腹",
            "核准回查": f"/api/material-flow/trace/{APPROVAL_DZ_NO}",
        },
    }
    return state


def trace_approval(approval_no: str) -> dict[str, Any] | None:
    ap = _find_by(MODULE_APPROVAL, "核准单号", approval_no)
    if ap is None:
        return None
    part = ap.get("部位", "")
    return {
        "核准单": _approval_summary(ap),
        "签出规则": "新增用料核准规则：由分析员按文物部位签出用料核准单，修复方案执行修复时按单领取已批准的料。",
        "部位证据": [_ev_brief(e) for e in _rows(MODULE_EVIDENCE) if e.get("部位") == part],
        "部位复核单": [r for r in _rows(MODULE_REVIEW) if part in str(r.get("部位", ""))],
        "核销流水": [t for t in _rows(MODULE_TXN) if approval_no in str(t.get("关联单据", "")) or ap.get("核销流水号") == t.get("流水号")],
        "批次台账": [b for b in _rows(MODULE_BATCH) if b.get("批次号") == ap.get("材料批次")],
        "原开工实施记录": [
            {k: p.get(k) for k in ("id", "关联方案", "操作步骤", "使用材料", "操作人", "操作日期", "status", "用料核准单号", "核准部位", "当次核准依据", "核销流水号")}
            for p in _rows(MODULE_PROCESS)
            if approval_no in str(p.get("用料核准单号", "")) or "青铜鼎" in str(p.get("关联方案", "")) and part == DING_ZU and str(p.get("id")) == "1"
        ],
        "回查结论": (
            f"青铜鼎{part}已开工部位（restore_process#1，2026-09-20）的当次核准依据为 {approval_no}"
            f"（分析员 {ap.get('签出分析员')}，{ap.get('签出日期')} 签出，核准 {ap.get('核准份数')}{ap.get('单位')}）；"
            "晚到的鼎腹冲突证据 PE-DF-02（2026-12-03）不改变、也不重复登记该开工审批。"
        ),
    }


def part_status(part: str) -> dict[str, Any]:
    state = flow_state()
    for item in state["部位结论"]:
        if item["部位"] == part:
            return item
    return {"部位": part, "说明": "该部位无场景记录"}
