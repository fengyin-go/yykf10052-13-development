#!/usr/bin/env python3
"""通过真实 HTTP 接口演练 B11 批量签名逐件核销验收链路。

用法：
  BASE_URL=http://127.0.0.1:8000 python3 scripts/verify_b11_http.py

脚本只依赖标准库，会依次调用通用动作接口和批量签名专用端点。
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from typing import Any

BASE_URL = os.environ.get("BASE_URL", "http://127.0.0.1:8000").rstrip("/")
FAILURES: list[str] = []
CHECKS = 0

A_RECEIPT = {
    "member_id": "A",
    "result_no": "HTTP-RES-B11-A",
    "receipt_no": "HTTP-RC-B11-A",
    "signature_value": "A-HTTP-SIGNATURE",
}
C_LATE_RECEIPT = {
    "member_id": "C",
    "result_no": "HTTP-RES-B11-C-SAME",
    "receipt_no": "HTTP-RC-B11-C-LATE",
    "same_number": True,
    "signature_value": "C-LATE-HTTP-SIGNATURE",
}
B_RECEIPT = {
    "member_id": "B",
    "result_no": "HTTP-RES-B11-B-LATE",
    "receipt_no": "HTTP-RC-B11-B-LATE",
}
C_NEW_RECEIPT = {
    "member_id": "C",
    "result_no": "HTTP-RES-B11-C-REISSUE",
    "receipt_no": "HTTP-RC-B11-C-NEW",
}


def request_json(method: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE_URL + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            body = response.read().decode("utf-8")
            return json.loads(body) if body else {}
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise AssertionError(f"HTTP {exc.code} {method} {path}: {body}") from exc


def wait_for_health() -> None:
    last_error: Exception | None = None
    for _ in range(60):
        try:
            health = request_json("GET", "/api/health")
            if health.get("ok"):
                print(f"[health] {health}")
                return
        except Exception as exc:  # noqa: BLE001 - 启动等待需要重试
            last_error = exc
            time.sleep(0.25)
    raise RuntimeError(f"后端未就绪：{last_error}")


def check(condition: bool, message: str) -> None:
    global CHECKS
    CHECKS += 1
    if condition:
        print(f"  PASS {CHECKS:02d}: {message}")
    else:
        FAILURES.append(message)
        print(f"  FAIL {CHECKS:02d}: {message}")


def action(batch_id: int, name: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
    return request_json(
        "POST",
        f"/api/batch_sign/{batch_id}/actions",
        {"action": name, "data": data or {}},
    )


def get_batch(batch_id: int) -> dict[str, Any]:
    return request_json("GET", f"/api/batch_sign/{batch_id}")


def member(batch: dict[str, Any], key: str) -> dict[str, Any]:
    return next(m for m in batch["members"] if m["member_id"] == key)


def main() -> int:
    wait_for_health()

    print("\n[1] 登记 B11 与 A、B、C 三件成员")
    created = request_json(
        "POST",
        "/api/batch_sign",
        {
            "values": {
                "批次编号": "B11-HTTP",
                "待签数量": "3",
                "完成数量": "0",
                "负责人": "HTTP 经办人",
                "附注": "HTTP 端到端 B11 演练",
            },
            "data": {"members": ["A", "B", "C"]},
        },
    )
    check(created.get("ok") is True, f"创建批次成功：{created.get('message')}")
    batch_id = created["entry"]["id"]
    batch = created["entry"]
    check(batch["待签数量"] == 3 and batch["完成数量"] == 0, "初始待签 3、完成 0")

    print("\n[2] A 登记正式受理联并提交唯一 A 回包")
    result = action(batch_id, "登记受理联", {"member_ids": ["A"], "acceptance_no": "HTTP-SL-B11-A"})
    check(result["ok"], result["message"])
    result = action(batch_id, "提交签名回包", {"receipts": [A_RECEIPT]})
    check(result["ok"], result["message"])
    batch = result["entry"]
    check(batch["完成数量"] == 1 and batch["核销明细数"] == 1, "只提交 A 后批量签名完成 1")
    check(member(batch, "A")["batch_writeoff"]["result_no"] == A_RECEIPT["result_no"], "A 已生成批次核销联")

    print("\n[3] 撤回 B 后投递 B 的迟到回包")
    result = action(batch_id, "撤回成员", {"member_ids": ["B"], "reason": "B 已撤回"})
    check(result["ok"], result["message"])
    result = action(batch_id, "提交签名回包", {"receipts": [B_RECEIPT]})
    check(result["ok"] is False and "已撤回" in result["message"], "B 回包被拒收且原因明确")
    batch = get_batch(batch_id)
    b = member(batch, "B")
    check(batch["完成数量"] == 1, "B 回包不增加完成数")
    check(b["status"] == "已撤回" and "不纳入完成数量" in b["unhandled_reason"], "B 保留明确未办原因")
    check(not b["batch_writeoff"] and not b["single_writeoff"], "B 没有任何领取/核销记录")

    print("\n[4] 本轮多选 A、C 封批并遮蔽 C 结果端回包")
    result = action(
        batch_id,
        "封批",
        {
            "member_ids": ["A", "C"],
            "round_id": "HTTP-R2",
            "acceptance_no": "HTTP-ACPT-R2",
            "mask_result_callback": True,
            "receipts": [C_LATE_RECEIPT],
        },
    )
    check(result["ok"], result["message"])
    batch = result["entry"]
    round_r2 = next(r for r in batch["rounds"] if r["round_id"] == "HTTP-R2")
    check(round_r2["member_ids"] == ["A", "C"], "本轮多选成员为 A、C")
    check(round_r2["acceptance_response"]["received"] is True, "已取得封批受理回包")
    check(round_r2["result_callback_status"].startswith("已遮蔽"), "结果端回包处于遮蔽状态")
    check("A" in round_r2["already_writeoff_members"], "已核销 A 被识别但不重计")
    check(batch["完成数量"] == 1, "封批后完成数仍为 1")

    print("\n[5] C 的合法迟到回包走专用单件确认端点")
    result = request_json(
        "POST",
        f"/api/batch_sign/{batch_id}/members/C/confirm",
        {"data": {"receipt": C_LATE_RECEIPT}},
    )
    check(result["ok"], result["message"])
    batch = result["entry"]
    c = member(batch, "C")
    claims = [link for link in batch["links"] if link["result_no"] == C_LATE_RECEIPT["result_no"]]
    check(c["single_writeoff"] is not None and c["batch_writeoff"] is None, "C 由单件通道领取，未生成原批核销联")
    check(len(claims) == 1 and claims[0]["channel"] == "single", "同号结果只有一次领取")
    check(claims[0]["intersects_sealed_round"] is True, "相交轮次已被识别")
    check(batch["完成数量"] == 1, "单件领取不改变原批完成数量口径")

    print("\n[6] 同号再次进入批量通道不得产生第二次领取")
    result = request_json(
        "POST",
        f"/api/batch_sign/{batch_id}/writeoffs",
        {"data": {"receipts": [C_LATE_RECEIPT]}},
    )
    check(result["ok"], result["message"])
    detail = result["entry"]["operation_result"]["details"][0]
    check(detail.get("idempotent") is True, "重复同号按原领取幂等返回")
    batch = get_batch(batch_id)
    check(len([link for link in batch["links"] if link["result_no"] == C_LATE_RECEIPT["result_no"]]) == 1, "结果号仍只有一条领取")

    print("\n[7] 专用恢复端点按原逐件联恢复批结果")
    result = request_json("POST", f"/api/batch_sign/{batch_id}/restore", {"data": {}})
    check(result["ok"], result["message"])
    batch = result["entry"]
    restored = batch["restore_result"]
    check(restored["completed_count"] == 1, "恢复后批次完成数为 1")
    check([item["member_id"] for item in restored["reprocessable"]] == ["C"], "恢复后只有 C 可再办")
    check(restored["blocked"][0]["result_no"] == C_LATE_RECEIPT["result_no"], "已被单件领取的同号被拦截")
    check(batch["待签数量"] == 3 and batch["核销明细数"] == 1, "批次人数仍为 3，核销明细仍为 1")
    check(len([link for link in batch["links"] if link["member_id"] == "A"]) == 1, "A 没有因恢复重复核销")

    print("\n[8] C 用新的合法结果号通过专用批量核销端点重新办理")
    result = request_json(
        "POST",
        f"/api/batch_sign/{batch_id}/writeoffs",
        {"data": {"receipts": [C_NEW_RECEIPT], "round_id": "HTTP-R2"}},
    )
    check(result["ok"], result["message"])
    batch = result["entry"]
    c = member(batch, "C")
    check(batch["完成数量"] == 2 and batch["核销明细数"] == 2, "C 重办后完成数与核销明细均为 2")
    check(c["batch_writeoff"]["result_no"] == C_NEW_RECEIPT["result_no"], "C 的新结果进入批次核销联")
    check(c["single_writeoff"]["result_no"] == C_LATE_RECEIPT["result_no"], "旧同号单件领取记录保留且未被复制")

    print("\n[9] 跨批次复用 A 的结果号必须被拒绝")
    other = request_json(
        "POST",
        "/api/batch_sign",
        {"values": {"批次编号": "B12-HTTP", "待签数量": "1", "完成数量": "0"}, "data": {"members": ["D"]}},
    )
    other_id = other["entry"]["id"]
    collision = action(
        batch_id=other_id,
        name="批量核销",
        data={"receipts": [{"member_id": "D", "result_no": A_RECEIPT["result_no"], "receipt_no": "D-DUP"}]},
    )
    check(collision["ok"] is False and "同一结果号只能核销一个待签项" in collision["message"], "跨批次重复结果号被拒绝")

    print("\n最终批次快照：")
    print(json.dumps(get_batch(batch_id), ensure_ascii=False, indent=2)[:12000])

    print(f"\n共执行 {CHECKS} 项断言，失败 {len(FAILURES)} 项。")
    if FAILURES:
        for failure in FAILURES:
            print(f" - {failure}")
        return 1
    print("B11 HTTP 验收链路全部通过。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
