#!/usr/bin/env python3
"""青铜鼎鼎腹/鼎足用料核准场景的执行驱动（经 HTTP API 走真实业务事务）。

顺序严格对应任务约定：
  0. 初始状态核对（两份鼎腹冲突证据生效、鼎足核准单已签出、批次10份）
  1. 鼎足按核准单核销 6 份 → 批次余 4 份；原开工 restore_process#1 回查锚定核准单
  2. 同时提交：材料分析复测借料 4 份、另一个已核准方案领料 4 份
  3. 经办人对据实退余单选择「交库房」→ 退余交接回执
  4. 回到材料分析：登记鼎腹复测报告并推进；办理复测借料后续 → 发等效新样
  5. 反向校验：复测单不得占用本批余料；额外第二笔方案领料必须被双领防护拒绝
  6. 另一个已核准方案核发四份余料 → 余料领用回执；批次结存 0
  7. 鼎腹核准单签出必须被「待判」规则拦截并留痕
  8. 汇总 /api/material-flow/state 与 trace 结果
运行：/workspace/backend/.venv/bin/python /workspace/scripts/run_scenario.py
"""
from __future__ import annotations

import json
import sqlite3
import sys
import urllib.error
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:8000"
DB_PATH = Path("/workspace/backend/runtime/workbench.sqlite3")

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ✅ {name}" + (f" — {detail}" if detail else ""))
    else:
        FAIL += 1
        print(f"  ❌ {name}" + (f" — {detail}" if detail else ""))


def call(method: str, path: str, body: dict | None = None, *, expect_ok: bool | None = None):
    url = BASE + path
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        payload = {"_http_error": exc.code, "_body": exc.read().decode("utf-8", "replace")}
    if expect_ok is not None and isinstance(payload, dict) and "ok" in payload:
        if payload["ok"] != expect_ok:
            print(f"  ⚠️  {method} {path} 期望 ok={expect_ok}，实际 ok={payload.get('ok')}：{payload.get('message')}")
    return payload


def list_rows(module: str) -> list[dict]:
    out, page = [], 1
    while True:
        p = call("GET", f"/api/{module}?page={page}&size=200")
        out.extend(p["items"])
        if len(out) >= p["total"] or not p["items"]:
            return out
        page += 1


def action(module: str, entry_id: int, act: str) -> dict:
    return call("POST", f"/api/{module}/{entry_id}/actions", {"action": act})


def create(module: str, values: dict) -> dict:
    return call("POST", f"/api/{module}", {"values": values})


def find(rows: list[dict], field: str, value: str):
    return next((r for r in rows if str(r.get(field)) == str(value)), None)


def main() -> int:
    print("=" * 78)
    print("步骤0：初始状态核对")
    print("=" * 78)
    state0 = call("GET", "/api/material-flow/state")
    check("服务可访问且场景总览就绪", "部位结论" in state0)
    fu = next(p for p in state0["部位结论"] if p["部位"] == "鼎腹")
    check("鼎腹初始为待判", fu["复核状态"] == "待判", fu["复核单号"])
    check("鼎腹两份相反证据均生效", fu["相反证据均生效"],
          f"{len(fu['关联证据'])}份：" + " / ".join(e["证据编号"] for e in fu["关联证据"]))
    dz = next(p for p in state0["部位结论"] if p["部位"] == "鼎足")
    check("鼎足已有核准单 YLHZ-QTDZ-2026-001",
          bool(dz["用料核准单"]) and dz["用料核准单"][0]["核准单号"] == "YLHZ-QTDZ-2026-001",
          dz["用料核准单"][0]["status"] if dz["用料核准单"] else "缺失")
    batch_main = find(list_rows("material_batch"), "批次号", "RC-BTA-20260920")
    check("主批次初始入库10、结存10、未核销",
          batch_main["入库份数"] == 10 and batch_main["当前结存份数"] == 10
          and batch_main["已核销份数"] == 0,
          f"入库{batch_main['入库份数']} 结存{batch_main['当前结存份数']}")
    sr = find(list_rows("surplus_return"), "退余单号", "SR-20261204-01")
    check("经办人退余申请已提交但未选保管位置",
          sr["status"] == "已提交待定位" and not str(sr.get("保管位置选择") or ""),
          f"位置字段='{sr.get('保管位置选择')}'")

    print("=" * 78)
    print("步骤1：鼎足先核销六份（按当次核准单）")
    print("=" * 78)
    ap_dz = find(list_rows("material_approval"), "核准单号", "YLHZ-QTDZ-2026-001")
    r = action("material_approval", ap_dz["id"], "核销用料")
    check("核销动作返回 ok", r.get("ok") is True, r.get("message", ""))
    ap_dz = call("GET", f"/api/material_approval/{ap_dz['id']}")
    check("核准单状态→已核销，核销6份",
          ap_dz["status"] == "已核销" and ap_dz["核销份数"] == 6, ap_dz.get("核销状态", ""))
    batch_main = find(list_rows("material_batch"), "批次号", "RC-BTA-20260920")
    check("主批次已核销6、结存4（四份余量）",
          batch_main["已核销份数"] == 6 and batch_main["当前结存份数"] == 4,
          f"已核销{batch_main['已核销份数']} 结存{batch_main['当前结存份数']}")
    proc1 = call("GET", "/api/restore_process/1")
    check("原开工记录 restore_process#1 回查锚定核准单",
          proc1.get("用料核准单号") == "YLHZ-QTDZ-2026-001" and proc1.get("核准部位") == "鼎足",
          proc1.get("用料核准单号", "未回写"))
    check("回查依据明确排除晚到鼎腹证据改写",
          "PE-DF-02" in str(proc1.get("当次核准依据", "")) and "不构成另一次审批" in str(proc1.get("当次核准依据", "")),
          "当次核准依据已留痕")
    txns = list_rows("material_txn")
    check("核销流水已记账(-6)",
          any(t["批次号"] == "RC-BTA-20260920" and t["份数变动"] == -6 for t in txns))

    print("=" * 78)
    print("步骤2：四份余料交接期间，同时提交两笔申请")
    print("=" * 78)
    cx_values = {
        "申请单号": "REQ-CX-20261204-01", "申请类型": "复测借料",
        "申请方": "材料分析室（分析员 陈思颖）",
        "关联文物/方案": "青铜鼎 ARTI-0001 / 鼎腹成分复核 PR-QTDF-2026-001",
        "关联部位/任务": "鼎腹冲突证据复测（冲突组 CF-DING-FU-2026-01）",
        "批次要求": "同批试剂或等效新样均可", "申请份数": 4, "申请日期": "2026-12-04",
        "申请事由": "鼎腹 PE-DF-01 与 PE-DF-02 两份生效证据结论相反，复测需借试剂/试样4份",
        "处置状态": "待办理",
        "备注说明": "材料分析同时发来的复测借料请求",
    }
    r_cx = create("material_request", cx_values)
    check("复测借料申请登记成功", r_cx.get("ok") is True and r_cx.get("entry"), r_cx.get("message", ""))
    cx_id = r_cx["entry"]["id"]

    pl_values = {
        "申请单号": "REQ-PL-20261204-02", "申请类型": "方案领料",
        "申请方": "鎏金铜佛像修复方案（restore_plan#4，状态：已审批，编制人李春生）",
        "关联文物/方案": "鎏金铜佛像修复方案 restore_plan#4（已核准）",
        "关联部位/任务": "鎏金铜佛像金属基体缓蚀封护工序",
        "批次要求": "同批金属保护试剂4份", "申请份数": 4, "申请日期": "2026-12-04",
        "申请事由": "另一个已核准的方案执行修复，按审批方案领取已批准的料4份",
        "处置状态": "待办理",
        "备注说明": "另一个已核准的方案提交的四份领料申请，与复测借料同时到达",
    }
    r_pl = create("material_request", pl_values)
    check("另一已核准方案领料申请登记成功", r_pl.get("ok") is True and r_pl.get("entry"), r_pl.get("message", ""))
    pl_id = r_pl["entry"]["id"]

    print("  —— 回到材料分析：登记鼎腹复测报告并推进到分析中 ——")
    ma_values = {
        "分析样品": "青铜鼎·鼎腹（冲突证据复测）",
        "分析方法": "XRF+SEM-EDS复核（等效新样对照）",
        "成分结果": "复测进行中：PE-DF-01（未见活性氯）与PE-DF-02（Cl 3.2%）冲突待裁定",
        "结构特征": "鼎腹粉状锈微区", "工艺判断": "待复测后确认",
        "分析人": "陈思颖/吴刚", "分析日期": "2026-12-04",
        "备注说明": "关联复测借料 REQ-CX-20261204-01、待判复核单 PR-QTDF-2026-001；后续凭等效新样 RCP-CX-20261204-01 复测",
    }
    r_ma = create("material_analysis", ma_values)
    check("材料分析新增鼎腹复测报告", r_ma.get("ok") is True, r_ma.get("message", ""))
    ma_id = r_ma["entry"]["id"]
    r_ma_act = action("material_analysis", ma_id, "送样登记")
    check("复测报告推进至「分析中」", r_ma_act.get("ok") is True and r_ma_act["entry"]["status"] == "分析中",
          r_ma_act.get("message", ""))

    print("=" * 78)
    print("步骤3：经办人选择退余保管位置 → 交库房")
    print("=" * 78)
    sr_id = sr["id"]
    r_loc = action("surplus_return", sr_id, "选择交库房")
    check("选择交库房成功并出回执", r_loc.get("ok") is True, r_loc.get("message", ""))
    sr = call("GET", f"/api/surplus_return/{sr_id}")
    check("退余单状态→已交库签收，回执 RCP-TY",
          sr["status"] == "已交库签收" and sr.get("回执号") == "RCP-TY-20261204-01"
          and "交库房" in sr.get("保管位置选择", ""), sr.get("保管位置选择", ""))
    receipts = list_rows("material_receipt")
    check("退余交接回执已签发且可执行",
          any(x["回执号"] == "RCP-TY-20261204-01" and x["回执状态"] == "已签发·可执行" for x in receipts))
    batch_main = find(list_rows("material_batch"), "批次号", "RC-BTA-20260920")
    check("主批次保管位置更新为库房", "库房" in batch_main["保管位置"], batch_main["保管位置"])

    print("=" * 78)
    print("步骤4：材料分析复测借料的后续 → 发放等效新样（不占余料）")
    print("=" * 78)
    r_cx_act = action("material_request", cx_id, "办理复测借料")
    check("复测借料后续办理成功", r_cx_act.get("ok") is True, r_cx_act.get("message", ""))
    cx_row = call("GET", f"/api/material_request/{cx_id}")
    check("复测单→已发放新样，批次为等效新批 RC-EQ",
          cx_row["status"] == "已发放新样" and cx_row.get("发放批次") == "RC-EQ-20261204"
          and cx_row.get("回执号") == "RCP-CX-20261204-01", cx_row.get("处置方式", ""))
    batch_eq = find(list_rows("material_batch"), "批次号", "RC-EQ-20261204")
    check("等效新批发出4份后结存16",
          batch_eq["已领出份数"] == 4 and batch_eq["当前结存份数"] == 16,
          f"已领出{batch_eq['已领出份数']} 结存{batch_eq['当前结存份数']}")
    batch_main = find(list_rows("material_batch"), "批次号", "RC-BTA-20260920")
    check("主批四份余料未被复测动用（结存仍4）", batch_main["当前结存份数"] == 4,
          f"主批结存{batch_main['当前结存份数']}")
    reviews = list_rows("part_review")
    pr = find(reviews, "复核单号", "PR-QTDF-2026-001")
    check("鼎腹复核单仍为待判且登记复测安排",
          pr["status"] == "待判" and "RCP-CX-20261204-01" in pr.get("复测安排", ""),
          pr.get("复测安排", "")[:60])
    receipts = list_rows("material_receipt")
    check("等效新样回执 RCP-CX 已签发",
          any(x["回执号"] == "RCP-CX-20261204-01" and x["份数"] == 4 for x in receipts))

    print("=" * 78)
    print("步骤5：双领防护反向校验")
    print("=" * 78)
    r_bad_cx = action("material_request", cx_id, "核发余料")
    check("复测单尝试占用余料被拒绝",
          r_bad_cx.get("ok") is False and "不得领用" in r_bad_cx.get("message", "")
          and "等效的新样" in r_bad_cx.get("message", ""),
          r_bad_cx.get("message", "")[:80])

    print("=" * 78)
    print("步骤6：另一个已核准方案实际领取四份余料")
    print("=" * 78)
    r_pl_act = action("material_request", pl_id, "核发余料")
    check("方案领料核发成功", r_pl_act.get("ok") is True, r_pl_act.get("message", ""))
    pl_row = call("GET", f"/api/material_request/{pl_id}")
    check("方案单→已核发，领取批次=主批余料，回执 RCP-PL",
          pl_row["status"] == "已核发" and pl_row.get("发放批次") == "RC-BTA-20260920"
          and pl_row.get("回执号") == "RCP-PL-20261204-02", pl_row.get("处置方式", ""))
    batch_main = find(list_rows("material_batch"), "批次号", "RC-BTA-20260920")
    check("主批四份余料领出后结存0、状态已处置完结、已领出4",
          batch_main["当前结存份数"] == 0 and batch_main["已领出份数"] == 4
          and batch_main["status"] == "已处置完结",
          f"结存{batch_main['当前结存份数']} 已领出{batch_main['已领出份数']} 状态{batch_main['status']}")
    txns = list_rows("material_txn")
    surplus_out = [t for t in txns if t["批次号"] == "RC-BTA-20260920" and "余料领用出库" in str(t.get("业务类型", ""))]
    check("余料领用流水仅一笔(-4→结存0)",
          len(surplus_out) == 1 and surplus_out[0]["份数变动"] == -4 and surplus_out[0]["结存后份数"] == 0,
          "; ".join(t["流水号"] for t in surplus_out))
    receipts = list_rows("material_receipt")
    check("余料领用回执 RCP-PL 已签发且可执行",
          any(x["回执号"] == "RCP-PL-20261204-02" and x["回执状态"] == "已签发·可执行"
              and "REQ-PL-20261204-02" in str(x.get("执行内容")) for x in receipts))
    r_repeat = action("material_request", pl_id, "核发余料")
    check("同一方案单重复核发被拒绝", r_repeat.get("ok") is False and "不能重复领用" in r_repeat.get("message", ""),
          r_repeat.get("message", "")[:80])

    # 跨申请双领探针：真实四份已由 REQ-PL-02 领走后，再建第三笔方案领料（同样4份），
    # 必须被「余料已核发」扫描拒绝；拒绝发生在记账前，随后清理探针行。
    probe = create("material_request", {
        "申请单号": "REQ-PL-20261204-03-PROBE", "申请类型": "方案领料",
        "申请方": "探针申请（应被双领防护拒绝）", "关联文物/方案": "探针",
        "关联部位/任务": "探针", "批次要求": "同批4份", "申请份数": 4,
        "申请日期": "2026-12-04", "申请事由": "验证四份余料不可同时被两笔申请领用", "处置状态": "待办理",
    })
    probe_id = probe["entry"]["id"]
    r_probe = action("material_request", probe_id, "核发余料")
    check("另一笔方案领料抢占四份余料被双领防护拒绝",
          r_probe.get("ok") is False and "已由申请单 REQ-PL-20261204-02" in r_probe.get("message", ""),
          r_probe.get("message", "")[:120])
    if DB_PATH.exists():
        con = sqlite3.connect(DB_PATH)
        try:
            row = con.execute("SELECT records FROM modules WHERE name='material_request'").fetchone()
            rows = json.loads(row[0])
            rows = [x for x in rows if x.get("申请单号") != "REQ-PL-20261204-03-PROBE"]
            con.execute("UPDATE modules SET records=? WHERE name='material_request'",
                        (json.dumps(rows, ensure_ascii=False),))
            con.commit()
        finally:
            con.close()
        print("  ℹ️  探针申请行已从台账清理（拒绝发生在任何记账之前）")

    print("=" * 78)
    print("步骤7：鼎腹核准单签出被待判规则拦截（留痕）")
    print("=" * 78)
    r_fu_ap = create("material_approval", {
        "核准单号": "YLHZ-QTDF-2026-002", "文物编号": "ARTI-0001", "文物名称": "青铜鼎",
        "部位": "鼎腹", "关联方案": "青铜鼎修复方案（restore_plan#1，鼎腹工序待复核）",
        "关联实施记录": "", "材料批次": "RC-BTA-20260920", "材料名称": "BTA 5%乙醇保护试剂",
        "核准份数": 4, "单位": "份", "签出分析员": "陈思颖（检测分析师）", "签出日期": "2026-12-04",
        "核准依据": "拟依据冲突证据之一（未裁定）", "覆盖工序": "拟覆盖鼎腹（应被拦截）",
        "备注说明": "规则校验探针：鼎腹待判期间尝试签出",
    })
    fu_ap_id = r_fu_ap["entry"]["id"]
    r_sign = action("material_approval", fu_ap_id, "分析员签出")
    check("鼎腹核准单签出被拒绝(ok=false)", r_sign.get("ok") is False, r_sign.get("message", "")[:120])
    fu_ap_after = call("GET", f"/api/material_approval/{fu_ap_id}")
    check("鼎腹草稿仍为待签出且拦截原因已留痕",
          fu_ap_after["status"] == "待签出" and "待判" in str(fu_ap_after.get("签出拦截说明", "")),
          "已留痕签出拦截说明")

    print("=" * 78)
    print("步骤8：最终查询（总览 / 部位 / 回查）")
    print("=" * 78)
    final_state = call("GET", "/api/material-flow/state")
    concl = final_state["处置结论"]
    check("总览：余料实际领取方=REQ-PL（另一已核准方案）",
          concl["本批四份余料实际领取方"]["申请单号"] == "REQ-PL-20261204-02",
          json.dumps(concl["本批四份余料实际领取方"], ensure_ascii=False))
    check("总览：复测续办=等效新样 RC-EQ",
          concl["复测借料续办路径"]["发放批次"] == "RC-EQ-20261204"
          and concl["复测借料续办路径"]["回执号"] == "RCP-CX-20261204-01",
          json.dumps(concl["复测借料续办路径"], ensure_ascii=False))
    check("总览：双领防护结论为仅一笔领用、复测未占余料",
          concl["双领防护"]["余料结存"] == 0
          and concl["双领防护"]["余料领用流水数"] == 1
          and concl["双领防护"]["复测是否占用余料"] is False)
    fu_final = call("GET", "/api/material-flow/part-status?part=" + urllib.parse.quote("鼎腹"))
    check("部位查询：鼎腹仍待判且无有效核准",
          fu_final["复核状态"] == "待判" and fu_final["是否放行"] is False
          and all(a["status"] == "待签出" for a in fu_final["用料核准单"]))
    trace = call("GET", "/api/material-flow/trace/YLHZ-QTDZ-2026-001")
    trace_ap = trace.get("核准单") or {}
    trace_proc = trace.get("原开工实施记录") or []
    check("回查：鼎足凭 YLHZ-QTDZ-2026-001 可追溯到原开工",
          bool(trace_ap) and trace_ap.get("核准单号") == "YLHZ-QTDZ-2026-001"
          and trace_proc and trace_proc[0].get("id") == 1
          and bool(trace.get("核销流水")),
          trace.get("回查结论", str(trace)[:160]) if trace else "trace 404")
    ma_rows = list_rows("material_analysis")
    retest_ma = find(ma_rows, "分析样品", "青铜鼎·鼎腹（冲突证据复测）")
    check("材料分析模块可见复测任务（分析中）",
          retest_ma is not None and retest_ma["status"] == "分析中",
          f"id={retest_ma['id'] if retest_ma else None}")

    print("=" * 78)
    print(f"执行完成：PASS={PASS}  FAIL={FAIL}")
    print("=" * 78)
    return 1 if FAIL else 0


if __name__ == "__main__":
    import urllib.parse  # noqa: E402
    sys.exit(main())
