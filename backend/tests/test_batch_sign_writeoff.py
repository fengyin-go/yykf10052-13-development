"""B11 批量签名逐件核销、跨通道唯一领取与恢复场景验收。

路由层只是把 ``data`` 透传给领域服务；HTTP 契约由
``scripts/verify_b11_http.py`` 和实际 uvicorn/curl 演练覆盖。
"""
from __future__ import annotations

import pytest

from app.services import SERVICES
from app.store import Store


B11_A = {"member_id": "A", "result_no": "RES-B11-A", "receipt_no": "RC-B11-A", "signature_value": "A-SIG"}
B11_C_LATE = {
    "member_id": "C",
    "result_no": "RES-B11-C-SAME",
    "receipt_no": "RC-B11-C-LATE",
    "same_number": True,
    "signature_value": "C-LATE-SIG",
}


@pytest.fixture
def svc(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKBENCH_DB", str(tmp_path / "b11-writeoff.sqlite3"))
    fresh_store = Store()
    # 领域服务和基类都通过各自模块的 store 全局访问仓库；测试中统一切到临时库。
    monkeypatch.setattr("app.services.batch_sign.store", fresh_store)
    monkeypatch.setattr("app.services.base.store", fresh_store)
    return SERVICES["batch_sign"]


def action(svc, batch_id: int, name: str, data: dict | None = None):
    entry, message = svc.run_action(batch_id, name, data or {})
    return {"ok": entry is not None, "message": message, "entry": entry}


def create_b11(svc) -> tuple[int, dict]:
    entry, missing = svc.create_entry(
        {
            "批次编号": "B11",
            "待签数量": "3",
            "完成数量": "0",
            "负责人": "经办人",
            "附注": "B11 逐件核销验收",
        },
        {"members": ["A", "B", "C"]},
    )
    assert entry is not None and not missing, missing
    return entry["id"], entry


def get_batch(svc, batch_id: int) -> dict:
    entry = svc.get_entry(batch_id)
    assert entry is not None
    return entry


def test_b11_full_narrative_writeoff_withdrawal_intersection_and_restore(svc):
    batch_id, batch = create_b11(svc)
    assert batch["批次编号"] == "B11"
    assert batch["待签数量"] == 3
    assert batch["完成数量"] == 0
    assert [m["member_id"] for m in batch["members"]] == ["A", "B", "C"]

    # A 已收到正式受理联，随后只提交 A 的签名回包。
    accepted = action(svc, batch_id, "登记受理联", {"member_ids": ["A"], "acceptance_no": "SL-B11-A-01"})
    assert accepted["ok"] is True, accepted["message"]

    submitted_a = action(svc, batch_id, "提交签名回包", {"receipts": [B11_A]})
    assert submitted_a["ok"] is True, submitted_a["message"]
    batch = submitted_a["entry"]
    assert batch["完成数量"] == 1
    assert batch["核销明细数"] == 1
    a = next(m for m in batch["members"] if m["member_id"] == "A")
    assert a["status"] == "已核销"
    assert a["batch_writeoff"]["result_no"] == "RES-B11-A"
    assert a["batch_writeoff"]["writeoff_no"].endswith("-001")

    # 撤回 B 后再投递 B 的回包：数量不增加，B 留下明确未办原因。
    withdrawn = action(svc, batch_id, "撤回成员", {"member_ids": ["B"], "reason": "B 已撤回"})
    assert withdrawn["ok"] is True, withdrawn["message"]

    b_receipt = {
        "member_id": "B",
        "result_no": "RES-B11-B-LATE",
        "receipt_no": "RC-B11-B-LATE",
    }
    rejected_b = action(svc, batch_id, "提交签名回包", {"receipts": [b_receipt]})
    assert rejected_b["ok"] is False
    assert "已撤回" in rejected_b["message"]

    batch = get_batch(svc, batch_id)
    assert batch["完成数量"] == 1
    b = next(m for m in batch["members"] if m["member_id"] == "B")
    assert b["status"] == "已撤回"
    assert "已撤回" in b["unhandled_reason"]
    assert b["batch_writeoff"] is None
    assert b["single_writeoff"] is None
    assert b["rejected_receipts"][0]["result_no"] == "RES-B11-B-LATE"

    # 本轮多选 A、C 封批；取得受理回包，但遮蔽 C 的结果端回包。
    sealed = action(
        svc,
        batch_id,
        "封批",
        {
            "member_ids": ["A", "C"],
            "round_id": "R2",
            "acceptance_no": "ACPT-B11-R2",
            "mask_result_callback": True,
            "receipts": [B11_C_LATE],
        },
    )
    assert sealed["ok"] is True, sealed["message"]
    batch = sealed["entry"]
    round_r2 = next(r for r in batch["rounds"] if r["round_id"] == "R2")
    assert round_r2["member_ids"] == ["A", "C"]
    assert round_r2["acceptance_response"]["received"] is True
    assert round_r2["result_callback_status"].startswith("已遮蔽")
    assert round_r2["masked_result_packets"][0]["result_no"] == "RES-B11-C-SAME"
    assert "A" in round_r2["already_writeoff_members"]
    assert batch["完成数量"] == 1  # 重选已核销 A 不得重计

    # 未消费的遮蔽回包不产生领取记录。
    assert all(link["result_no"] != "RES-B11-C-SAME" for link in batch["links"])

    # C 的合法迟到回包改走单件服务并单独确认。
    single = action(
        svc,
        batch_id,
        "单件确认",
        {"member_id": "C", "receipt": B11_C_LATE},
    )
    assert single["ok"] is True, single["message"]
    batch = single["entry"]
    c = next(m for m in batch["members"] if m["member_id"] == "C")
    assert c["single_writeoff"] is not None
    assert c["batch_writeoff"] is None
    assert c["single_writeoff"]["result_no"] == "RES-B11-C-SAME"
    assert c["single_writeoff"]["intersects_sealed_round"] is True
    # 相交检查只产生一个结果号领取；原批遮蔽包没有第二次领取。
    same_claims = [link for link in batch["links"] if link["result_no"] == "RES-B11-C-SAME"]
    assert len(same_claims) == 1
    assert same_claims[0]["channel"] == "single"
    assert batch["完成数量"] == 1
    assert batch["单件核销数"] == 1

    # 同一结果号再次进入原批通道只能幂等识别，不能生成第二张核销联。
    duplicate_attempt = action(svc, batch_id, "批量核销", {"receipts": [B11_C_LATE]})
    assert duplicate_attempt["ok"] is True
    detail = duplicate_attempt["entry"]["operation_result"]["details"][0]
    assert detail["idempotent"] is True
    batch = get_batch(svc, batch_id)
    assert len([link for link in batch["links"] if link["result_no"] == "RES-B11-C-SAME"]) == 1

    # 用原逐件联恢复批结果：A 保持原核销，B 排除，C 仍是原批唯一可再办项。
    restored = action(svc, batch_id, "恢复批结果", {})
    assert restored["ok"] is True, restored["message"]
    batch = restored["entry"]
    restore_result = batch["restore_result"]
    assert restore_result["completed_count"] == 1
    assert [item["member_id"] for item in restore_result["reprocessable"]] == ["C"]
    assert restore_result["blocked"][0]["result_no"] == "RES-B11-C-SAME"
    assert batch["待签数量"] == 3
    assert batch["完成数量"] == 1
    assert batch["核销明细数"] == 1

    # A 与批次人数回查不重计：A 仍只有一张原批次核销联。
    a_links = [link for link in batch["links"] if link["member_id"] == "A"]
    assert len(a_links) == 1
    assert a_links[0]["writeoff_no"].endswith("-001")

    # C 只能使用新的合法结果号重新办理；旧同号仍被单件通道唯一锁定。
    c_new = {"member_id": "C", "result_no": "RES-B11-C-REISSUE", "receipt_no": "RC-B11-C-NEW"}
    redo_c = action(svc, batch_id, "批量核销", {"receipts": [c_new], "round_id": "R2"})
    assert redo_c["ok"] is True, redo_c["message"]
    batch = redo_c["entry"]
    assert batch["完成数量"] == 2
    assert batch["核销明细数"] == 2
    c = next(m for m in batch["members"] if m["member_id"] == "C")
    assert c["batch_writeoff"]["result_no"] == "RES-B11-C-REISSUE"
    assert c["single_writeoff"]["result_no"] == "RES-B11-C-SAME"
    assert c["batch_writeoff"]["cross_channel_rehandle"] is True

    # 跨批次重复结果号必须被拒绝，而不是再次领取。
    other_created, other_missing = svc.create_entry(
        {"批次编号": "B12", "待签数量": "1", "完成数量": "0"},
        {"members": ["D"]},
    )
    assert other_created is not None and not other_missing
    other_id = other_created["id"]
    collision = action(
        svc,
        other_id,
        "批量核销",
        {"receipts": [{"member_id": "D", "result_no": "RES-B11-A", "receipt_no": "RC-D-DUP"}]},
    )
    assert collision["ok"] is False
    assert "同一结果号只能核销一个待签项" in collision["message"]


def test_batch_package_writes_off_multiple_members_and_counts_match_details(svc):
    created, missing = svc.create_entry(
        {"批次编号": "B-MULTI", "待签数量": "2", "完成数量": "0"},
        {"members": ["D", "E"]},
    )
    assert created is not None and not missing
    batch_id = created["id"]

    result = action(
        svc,
        batch_id,
        "提交签名回包",
        {
            "receipts": [
                {"member_id": "D", "result_no": "RES-D-1", "receipt_no": "RC-D-1"},
                {"member_id": "E", "result_no": "RES-E-1", "receipt_no": "RC-E-1"},
            ]
        },
    )
    assert result["ok"] is True, result["message"]
    batch = result["entry"]
    assert batch["完成数量"] == 2
    assert batch["核销明细数"] == 2
    assert len(batch["links"]) == 2
    assert {link["member_id"] for link in batch["links"]} == {"D", "E"}


def test_restore_recovers_masked_batch_receipt_without_single_claim(svc):
    created, missing = svc.create_entry(
        {"批次编号": "B-RECOVER", "待签数量": "2", "完成数量": "0"},
        {"members": ["D", "E"]},
    )
    assert created is not None and not missing
    batch_id = created["id"]
    c_receipt = {"member_id": "D", "result_no": "RES-RECOVER-D", "receipt_no": "RC-RECOVER-D"}

    sealed = action(
        svc,
        batch_id,
        "封批",
        {"member_ids": ["D", "E"], "round_id": "R1", "mask_result_callback": True, "receipts": [c_receipt]},
    )
    assert sealed["ok"] is True
    assert sealed["entry"]["完成数量"] == 0

    restored = action(svc, batch_id, "恢复批结果", {})
    assert restored["ok"] is True, restored["message"]
    batch = restored["entry"]
    assert batch["完成数量"] == 1
    assert batch["restore_result"]["restored_count"] == 1
    assert [item["member_id"] for item in batch["restore_result"]["reprocessable"]] == ["E"]
    d = next(m for m in batch["members"] if m["member_id"] == "D")
    assert d["batch_writeoff"]["result_no"] == "RES-RECOVER-D"


def test_single_confirm_only_marks_intersection_when_member_was_sealed(svc):
    created, missing = svc.create_entry(
        {"批次编号": "B-INTERSECT", "待签数量": "2", "完成数量": "0"},
        {"members": ["A", "B"]},
    )
    assert created is not None and not missing
    batch_id = created["id"]

    sealed = action(svc, batch_id, "封批", {"member_ids": ["A"], "round_id": "R1"})
    assert sealed["ok"] is True

    confirmed_b = action(
        svc,
        batch_id,
        "单件确认",
        {"member_id": "B", "receipt": {"member_id": "B", "result_no": "RES-B-SOLO", "receipt_no": "RC-B"}},
    )
    assert confirmed_b["ok"] is True, confirmed_b["message"]
    batch = confirmed_b["entry"]
    b = next(m for m in batch["members"] if m["member_id"] == "B")
    assert b["single_writeoff"]["intersects_sealed_round"] is False
    assert b["single_writeoff"]["owner"] == "单件服务接手"

    confirmed_a = action(
        svc,
        batch_id,
        "单件确认",
        {"member_id": "A", "receipt": {"member_id": "A", "result_no": "RES-A-SOLO", "receipt_no": "RC-A"}},
    )
    assert confirmed_a["ok"] is True, confirmed_a["message"]
    a = next(m for m in confirmed_a["entry"]["members"] if m["member_id"] == "A")
    assert a["single_writeoff"]["intersects_sealed_round"] is True
    assert a["single_writeoff"]["round_id"] == "R1"
