"""批量签名领域服务。

除通用批次状态流转外，本服务维护批次内的“待签成员 / 封批轮次 / 逐件核销联”：

* 一个批次可以登记 A、B、C 等多个待签成员；
* 封批只产生受理回包和逐件受理关联，不直接消费签名结果；
* 批量签名回包按件核销，每件生成一张逐件核销联；
* 单件服务可以凭真实回执确认一件，但同一结果号在全部批次中只能领取一次；
* 封批已受理而结果回包未落到结果端时，可用原逐件联/实际回执恢复批次结果；
* 已撤回成员永远不进入完成数量。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


def now_text() -> str:
    """返回本地时间的秒级文本，便于审计轨迹展示。"""
    return datetime.now().replace(microsecond=0).isoformat()


def member_specs(value: Any) -> list[dict[str, str]]:
    """把字符串、字符串列表或成员字典归一化为成员规格。"""
    if value is None or value == "":
        return []
    if isinstance(value, dict):
        value = [value]
    if isinstance(value, (list, tuple)):
        specs: list[dict[str, str]] = []
        for raw in value:
            if isinstance(raw, dict):
                key = raw.get("member_id") or raw.get("item_no") or raw.get("member")
                key = key or raw.get("成员编号") or raw.get("成员") or raw.get("编号") or raw.get("name")
                if key is None or str(key).strip() == "":
                    continue
                name = raw.get("name") or raw.get("member_name") or raw.get("成员名称") or key
                specs.append({"key": str(key).strip(), "name": str(name).strip()})
            else:
                key = str(raw).strip()
                if key:
                    specs.append({"key": key, "name": key})
        return specs
    key = str(value).strip()
    return [{"key": key, "name": key}] if key else []


def normalize_receipt(raw: Any, default_member: str | None = None) -> dict[str, Any]:
    """归一化一条签名回包/回执，兼容中英文字段名。"""
    if not isinstance(raw, dict):
        raw = {"result_no": raw}

    member = (
        raw.get("member_id")
        or raw.get("item_no")
        or raw.get("member")
        or raw.get("成员编号")
        or raw.get("成员")
        or default_member
    )
    result_no = (
        raw.get("result_no")
        or raw.get("result_id")
        or raw.get("结果编号")
        or raw.get("结果号")
        or raw.get("signature_result")
    )
    receipt_no = (
        raw.get("receipt_no")
        or raw.get("receipt_id")
        or raw.get("回执编号")
        or raw.get("回执号")
        or raw.get("受理回执号")
        or ""
    )
    link_no = raw.get("link_no") or raw.get("writeoff_link_no") or raw.get("逐件核销联") or ""
    return {
        "member_id": str(member).strip() if member is not None else "",
        "result_no": str(result_no).strip() if result_no is not None else "",
        "receipt_no": str(receipt_no).strip(),
        "link_no": str(link_no).strip(),
        "signature_value": str(raw.get("signature_value") or raw.get("签名值") or ""),
        "signed_at": str(raw.get("signed_at") or raw.get("签名时间") or raw.get("received_at") or ""),
        "same_number": bool(raw.get("same_number", raw.get("同号", False))),
        "remark": str(raw.get("remark") or raw.get("备注") or ""),
    }


class BatchSignService(BaseModuleService):
    MODULE = "batch_sign"
    ENTITY = "批量签名"
    OPERATION_TERM = "批次确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["批次编号", "待签数量", "完成数量", "批次状态", "负责人", "附注"]
    REQUIRED_FIELDS = ["批次编号", "待签数量", "完成数量"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"批次确认": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    # 自定义动作的中文别名；路由层只负责把 data 透传进来。
    CUSTOM_ACTIONS: dict[str, str] = {
        "登记成员": "add_members",
        "添加成员": "add_members",
        "新增成员": "add_members",
        "批量登记成员": "add_members",
        "撤回成员": "withdraw_members",
        "成员撤回": "withdraw_members",
        "撤回待签项": "withdraw_members",
        "登记受理联": "accept_members",
        "受理成员": "accept_members",
        "确认受理": "accept_members",
        "封批": "seal_batch",
        "批量封批": "seal_batch",
        "选择封批": "seal_batch",
        "封批受理": "seal_batch",
        "提交签名回包": "submit_results",
        "提交回包": "submit_results",
        "批量核销": "submit_results",
        "逐件核销": "submit_results",
        "批量签名核销": "submit_results",
        "核销签名结果": "submit_results",
        "单件确认": "confirm_member",
        "确认单件结果": "confirm_member",
        "单件服务确认": "confirm_member",
        "按回执确认": "confirm_member",
        "单件核销": "confirm_member",
        "恢复批结果": "restore_batch",
        "恢复批次结果": "restore_batch",
        "逐件联恢复": "restore_batch",
        "按逐件联恢复": "restore_batch",
    }

    # ------------------------------------------------------------------
    # 基类契约
    # ------------------------------------------------------------------

    def create_entry(
        self, values: dict[str, Any], context: dict[str, Any] | None = None
    ) -> tuple[dict[str, Any] | None, list[str]]:
        with store.edit(self.MODULE):
            return self._create_entry(values, context or {})

    def _create_entry(
        self, values: dict[str, Any], context: dict[str, Any] | None = None
    ) -> tuple[dict[str, Any] | None, list[str]]:
        entry, missing = super()._create_entry(values)
        if entry is None:
            return None, missing
        self._ensure_structure(entry)
        members = member_specs(
            context.get("members")
            or context.get("member_specs")
            or values.get("members")
            or values.get("成员")
        )
        if members:
            self._add_members(entry, members)
        self._recount(entry)
        return entry, []

    def run_action(
        self, entry_id: int, action: str, context: dict[str, Any] | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            return self._run_action(entry_id, action, context or {})

    def _run_action(
        self,
        entry_id: int,
        action: str,
        context: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        handler_name = self.CUSTOM_ACTIONS.get(action.strip())
        if handler_name is not None:
            handler = getattr(self, handler_name)
            return handler(entry, context or {})

        return super()._run_action(entry_id, action)

    def after_action(self, entry: dict[str, Any], action: str) -> None:
        """通用状态动作后，保持嵌套核销统计与清单数量一致。"""
        self._ensure_structure(entry)
        self._recount(entry)

    def domain_snapshot(self) -> dict[str, Any]:
        snapshot = super().domain_snapshot()
        rows = store.rows(self.MODULE)
        members = [m for row in rows for m in row.get("members", [])]
        links = [link for row in rows for link in row.get("links", [])]
        snapshot.update(
            {
                "member_count": len(members),
                "writeoff_count": sum(1 for link in links if link.get("status") == "已核销"),
                "withdrawn_member_count": sum(1 for m in members if m.get("status") == "已撤回"),
                "result_claim_count": len({link.get("result_no") for link in links if link.get("result_no")}),
            }
        )
        return snapshot

    # ------------------------------------------------------------------
    # 结构与统计
    # ------------------------------------------------------------------

    @staticmethod
    def _ensure_structure(batch: dict[str, Any]) -> dict[str, Any]:
        batch.setdefault("members", [])
        batch.setdefault("rounds", [])
        batch.setdefault("links", [])
        batch.setdefault("events", [])
        batch.setdefault("receipts", [])
        batch.setdefault("conflicts", [])
        batch.setdefault("operation_result", None)
        batch.setdefault("restore_result", None)
        for member in batch["members"]:
            member.setdefault("included_round_ids", [])
            member.setdefault("acceptance_history", [])
            member.setdefault("writeoff_history", [])
            member.setdefault("rejected_receipts", [])
            member.setdefault("claim_conflicts", [])
            member.setdefault("acceptance", None)
            member.setdefault("batch_writeoff", None)
            member.setdefault("single_writeoff", None)
            member.setdefault("unhandled_reason", "")
        return batch

    @staticmethod
    def _batch_no(batch: dict[str, Any]) -> str:
        return str(batch.get("批次编号") or batch.get("id") or "BATCH")

    def _find_member(self, batch: dict[str, Any], key: str) -> dict[str, Any] | None:
        key = str(key or "").strip()
        return next(
            (
                m
                for m in batch.get("members", [])
                if str(m.get("member_id") or m.get("item_no") or "").strip() == key
            ),
            None,
        )

    def _find_round(self, batch: dict[str, Any], round_id: str) -> dict[str, Any] | None:
        return next((r for r in batch.get("rounds", []) if r.get("round_id") == round_id), None)

    def _find_result_claim(self, result_no: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        """跨批次查找结果号的唯一领取记录。"""
        result_no = str(result_no or "").strip()
        if not result_no:
            return None, None
        for batch in store.rows(self.MODULE):
            for link in batch.get("links", []):
                if str(link.get("result_no") or "").strip() == result_no:
                    return batch, link
        return None, None

    @staticmethod
    def _batch_completed(batch: dict[str, Any]) -> int:
        return sum(1 for m in batch.get("members", []) if m.get("batch_writeoff"))

    def _recount(self, batch: dict[str, Any]) -> None:
        """核销状态回写批次清单；有逐件明细时，完成数必须等于批次核销明细数。"""
        members = batch.get("members") or []
        if members:
            batch["待签数量"] = len(members)
            batch["完成数量"] = self._batch_completed(batch)
            batch["成员总数"] = len(members)
            batch["有效成员数"] = sum(1 for m in members if m.get("status") != "已撤回")
            batch["撤回数量"] = sum(1 for m in members if m.get("status") == "已撤回")
            batch["单件核销数"] = sum(1 for m in members if m.get("single_writeoff"))
            batch["待办成员数"] = sum(
                1
                for m in members
                if m.get("status") != "已撤回" and not m.get("batch_writeoff")
            )
        batch["核销明细数"] = len(
            {
                link.get("member_id"): link
                for link in batch.get("links", [])
                if link.get("status") == "已核销" and link.get("channel") != "single"
            }
        )
        if members:
            assert int(batch["完成数量"]) == int(batch["核销明细数"]), "完成数必须等于批次核销明细"

    def _event(self, batch: dict[str, Any], action: str, message: str, **extra: Any) -> None:
        event = {"at": now_text(), "action": action, "message": message}
        event.update(extra)
        batch.setdefault("events", []).append(event)
        batch["operation_result"] = {
            "at": event["at"],
            "action": action,
            "message": message,
            **extra,
        }

    def _add_members(self, batch: dict[str, Any], specs: list[dict[str, str]]) -> list[str]:
        added: list[str] = []
        batch_no = self._batch_no(batch)
        for spec in specs:
            key = spec["key"]
            if self._find_member(batch, key) is not None:
                continue
            member = {
                "member_id": key,
                "item_no": key,
                "name": spec.get("name") or key,
                "status": "待签",
                "included_round_ids": [],
                "current_round_id": None,
                "item_link_no": f"LIAN-{batch_no}-{key}",
                "acceptance": None,
                "acceptance_history": [],
                "batch_writeoff": None,
                "single_writeoff": None,
                "writeoff_history": [],
                "rejected_receipts": [],
                "claim_conflicts": [],
                "unhandled_reason": "",
                "created_at": now_text(),
            }
            batch["members"].append(member)
            added.append(key)
            self._event(batch, "登记成员", f"已登记待签成员 {key}", member_id=key)
        if added:
            batch["批次状态"] = f"待封批（{len(batch['members'])}件）"
        return added

    # ------------------------------------------------------------------
    # 成员登记、撤回与受理
    # ------------------------------------------------------------------

    def add_members(self, batch: dict[str, Any], context: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        self._ensure_structure(batch)
        raw = context.get("members") or context.get("member_specs") or context.get("member_ids")
        raw = raw or context.get("items") or context.get("member")
        specs = member_specs(raw)
        if not specs:
            return None, "请提供 members，例如 {\"members\":[\"A\",\"B\",\"C\"]}"
        before = {m["member_id"] for m in batch["members"]}
        added = self._add_members(batch, specs)
        existed = [s["key"] for s in specs if s["key"] in before]
        self._recount(batch)
        message = f"已登记 {len(added)} 件成员：{('、'.join(added)) or '无新增'}"
        if existed:
            message += f"；已存在并跳过：{'、'.join(existed)}"
        return batch, message

    def withdraw_members(self, batch: dict[str, Any], context: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        self._ensure_structure(batch)
        raw = (
            context.get("member_ids")
            or context.get("members")
            or context.get("selected")
            or context.get("items")
            or context.get("member_id")
            or context.get("member")
        )
        specs = member_specs(raw)
        if not specs:
            return None, "请提供要撤回的 member_id 或 member_ids"

        withdrawn: list[str] = []
        skipped: list[str] = []
        for spec in specs:
            member = self._find_member(batch, spec["key"])
            if member is None:
                skipped.append(f"{spec['key']}（不存在）")
                continue
            if member.get("status") == "已撤回":
                skipped.append(f"{spec['key']}（已撤回）")
                continue
            if member.get("batch_writeoff") or member.get("single_writeoff"):
                skipped.append(f"{spec['key']}（已有有效结果，不能撤回）")
                continue
            reason = str(
                context.get("reason")
                or context.get("withdraw_reason")
                or "经办人撤回；该件不纳入本轮核销，也不计入完成数量"
            )
            member["status"] = "已撤回"
            member["unhandled_reason"] = reason
            member["withdraw_reason"] = reason
            member["withdrawn_at"] = now_text()
            withdrawn.append(spec["key"])
            self._event(
                batch,
                "撤回成员",
                f"成员 {spec['key']} 已撤回：{reason}",
                member_id=spec["key"],
                reason=reason,
            )

        self._recount(batch)
        if not withdrawn and skipped:
            return None, "撤回未执行：" + "；".join(skipped)
        message = f"已撤回成员：{'、'.join(withdrawn) if withdrawn else '无'}"
        if skipped:
            message += f"；未处理：{'、'.join(skipped)}"
        return batch, message

    def accept_members(self, batch: dict[str, Any], context: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        self._ensure_structure(batch)
        raw = context.get("member_ids") or context.get("members") or context.get("selected") or context.get("items") or context.get("member_id")
        specs = member_specs(raw)
        if not specs:
            return None, "请提供需要登记正式受理联的成员"

        batch_no = self._batch_no(batch)
        common_no = str(context.get("acceptance_no") or context.get("receipt_no") or f"ACPT-{batch_no}")
        accepted: list[str] = []
        for spec in specs:
            member = self._find_member(batch, spec["key"])
            if member is None:
                return None, f"成员 {spec['key']} 不属于批次 {batch_no}"
            if member.get("status") == "已撤回":
                return None, f"成员 {spec['key']} 已撤回，不能登记受理联"
            acceptance_no = common_no if len(specs) == 1 or context.get("same_acceptance_no") else f"{common_no}-{spec['key']}"
            credential = {
                "acceptance_no": acceptance_no,
                "kind": context.get("kind") or "正式受理联",
                "round_id": context.get("round_id"),
                "received_at": now_text(),
            }
            member["acceptance"] = credential
            member.setdefault("acceptance_history", []).append(credential)
            if member.get("status") == "待签":
                member["status"] = "已受理"
            accepted.append(spec["key"])
            self._event(batch, "登记受理联", f"成员 {spec['key']} 已收到正式受理联 {acceptance_no}", member_id=spec["key"])
        self._recount(batch)
        return batch, f"已登记 {len(accepted)} 件正式受理联：{'、'.join(accepted)}"

    # ------------------------------------------------------------------
    # 封批轮次
    # ------------------------------------------------------------------

    def seal_batch(self, batch: dict[str, Any], context: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        self._ensure_structure(batch)
        raw = context.get("member_ids") or context.get("selected") or context.get("members") or context.get("items")
        specs = member_specs(raw)
        if not specs and context.get("all_members"):
            specs = [
                {"key": m["member_id"], "name": m.get("name", m["member_id"])}
                for m in batch["members"]
                if m.get("status") != "已撤回"
            ]
        if not specs:
            return None, "请通过 member_ids 多选本轮封批成员，例如 ['A','C']"

        # 封批前先做完整校验，避免生成半轮受理记录。
        resolved: list[dict[str, Any]] = []
        for spec in specs:
            member = self._find_member(batch, spec["key"])
            if member is None:
                return None, f"封批失败：成员 {spec['key']} 尚未登记"
            if member.get("status") == "已撤回":
                return None, f"封批失败：成员 {spec['key']} 已撤回，不能纳入本轮"
            resolved.append({"spec": spec, "member": member})

        requested_round = str(context.get("round_id") or context.get("round_no") or f"R{len(batch['rounds']) + 1}")
        round_id = requested_round
        suffix = 2
        while self._find_round(batch, round_id) is not None:
            round_id = f"{requested_round}-{suffix}"
            suffix += 1

        batch_no = self._batch_no(batch)
        acceptance_no = str(context.get("acceptance_no") or f"ACPT-{batch_no}-{round_id}")
        mask_callback = bool(
            context.get("mask_result_callback")
            or context.get("hide_result_callback")
            or context.get("masked")
            or context.get("result_callback_delivered") is False
            or context.get("deliver_results") is False
        )
        packet_raw = context.get("receipts") or context.get("result_packets") or context.get("result_callbacks") or []
        packets = [normalize_receipt(item) for item in packet_raw] if isinstance(packet_raw, (list, tuple)) else []
        masked_packets = []
        for packet in packets:
            packet["masked"] = bool(mask_callback)
            packet["delivered_to_result_end"] = not mask_callback
            masked_packets.append(packet)

        item_links: list[dict[str, Any]] = []
        already_completed: list[str] = []
        for item in resolved:
            key = item["spec"]["key"]
            member = item["member"]
            link_no = f"LIAN-{batch_no}-{key}-{round_id}"
            item_link = {
                "link_no": link_no,
                "original_link_no": member.get("item_link_no"),
                "member_id": key,
                "round_id": round_id,
                "acceptance_no": f"{acceptance_no}-{key}",
                "status": "已纳入封批",
                "created_at": now_text(),
            }
            item_links.append(item_link)
            if round_id not in member.setdefault("included_round_ids", []):
                member["included_round_ids"].append(round_id)
            member["current_round_id"] = round_id
            credential = {
                "acceptance_no": item_link["acceptance_no"],
                "kind": "封批受理回包",
                "round_id": round_id,
                "received_at": now_text(),
            }
            member["acceptance"] = credential
            member.setdefault("acceptance_history", []).append(credential)
            if member.get("batch_writeoff") or member.get("single_writeoff"):
                already_completed.append(key)
            elif member.get("status") == "待签":
                member["status"] = "已受理"

        round_record = {
            "round_id": round_id,
            "title": str(context.get("title") or f"第 {len(batch['rounds']) + 1} 轮封批"),
            "member_ids": [item["spec"]["key"] for item in resolved],
            "seal_status": "封批受理",
            "acceptance_no": acceptance_no,
            "accepted_at": now_text(),
            "acceptance_response": {
                "ok": True,
                "acceptance_no": acceptance_no,
                "received": True,
                "member_count": len(resolved),
                "message": "封批受理回包已取得",
            },
            "result_callback_status": "已遮蔽，未落到结果端" if mask_callback else "待结果端另一步核销",
            "masked_result_packets": masked_packets,
            "item_links": item_links,
            "consumed": False,
            "already_writeoff_members": already_completed,
            "owner": "batch_seal",
        }
        batch["rounds"].append(round_record)
        if batch.get("status") == "草稿":
            batch["status"] = "待确认"
            batch["pending"] = True
        batch["批次状态"] = f"封批已受理（{round_id}，{len(resolved)}件）"
        self._recount(batch)

        note = "；结果端回包已遮蔽" if mask_callback else ""
        if already_completed:
            note += f"；已核销成员仅纳入轮次、不重计：{'、'.join(already_completed)}"
        message = f"封批受理成功：{round_id} 已取得 {len(resolved)} 件受理回包{note}"
        self._event(
            batch,
            "封批",
            message,
            round_id=round_id,
            member_ids=round_record["member_ids"],
            acceptance_no=acceptance_no,
            masked=mask_callback,
            already_writeoff=already_completed,
        )
        return batch, message

    # ------------------------------------------------------------------
    # 结果回包核销与单件确认
    # ------------------------------------------------------------------

    def _consume_receipt(
        self,
        batch: dict[str, Any],
        receipt: dict[str, Any],
        *,
        channel: str,
        round_id: str | None = None,
    ) -> dict[str, Any]:
        key = receipt.get("member_id", "")
        result_no = receipt.get("result_no", "")
        detail: dict[str, Any] = {
            "member_id": key,
            "result_no": result_no,
            "channel": channel,
            "ok": False,
        }

        if not key:
            detail["code"] = "MEMBER_REQUIRED"
            detail["reason"] = "回包缺少待签成员编号，无法凭逐件核销联关联"
            return detail
        member = self._find_member(batch, key)
        if member is None:
            detail["code"] = "MEMBER_NOT_FOUND"
            detail["reason"] = f"成员 {key} 不属于批次 {self._batch_no(batch)}"
            return detail
        if not result_no:
            detail["code"] = "RESULT_NO_REQUIRED"
            detail["reason"] = f"成员 {key} 的回包缺少结果编号"
            return detail

        # 同一结果号全局只准核销一个待签项；重复投递同一核销联时幂等返回。
        owner_batch, existing_link = self._find_result_claim(result_no)
        if existing_link is not None:
            same_member = existing_link.get("member_id") == key and owner_batch is batch
            if same_member and existing_link.get("status") == "已核销":
                detail.update(
                    ok=True,
                    idempotent=True,
                    code="IDEMPOTENT_CLAIM",
                    writeoff_no=existing_link.get("writeoff_no"),
                    owner=existing_link.get("owner"),
                    round_id=existing_link.get("round_id"),
                    reason="同一结果号重复投递，按原逐件核销联幂等处理，不重复领取",
                )
                return detail
            reason = (
                f"结果号 {result_no} 已由批次 {owner_batch.get('批次编号') if owner_batch else '其他批次'} "
                f"的成员 {existing_link.get('member_id')} 领取；同一结果号只能核销一个待签项"
            )
            conflict = {
                "at": now_text(),
                "result_no": result_no,
                "requested_member": key,
                "claimed_batch": owner_batch.get("批次编号") if owner_batch else None,
                "claimed_member": existing_link.get("member_id"),
                "existing_writeoff_no": existing_link.get("writeoff_no"),
                "reason": reason,
            }
            member.setdefault("claim_conflicts", []).append(conflict)
            batch.setdefault("conflicts", []).append(conflict)
            member["unhandled_reason"] = reason
            detail.update(code="DUPLICATE_RESULT", reason=reason, conflict=conflict)
            self._event(batch, "结果号冲突", reason, member_id=key, result_no=result_no)
            return detail

        if member.get("status") == "已撤回":
            reason = (
                f"成员 {key} 已撤回：{member.get('withdraw_reason') or member.get('unhandled_reason') or '撤回原因未登记'}"
                "；其回包不予核销，不纳入完成数量"
            )
            rejected = {**receipt, "at": now_text(), "channel": channel, "reason": reason, "code": "WITHDRAWN"}
            member.setdefault("rejected_receipts", []).append(rejected)
            member["unhandled_reason"] = reason
            detail.update(code="WITHDRAWN", reason=reason)
            self._event(batch, "拒收撤回成员回包", reason, member_id=key, result_no=result_no)
            return detail

        # 同一通道/账册内，一件只能有一张有效核销联。跨通道的旧单件领取
        # 不阻止原批用“新的合法结果号”重新办理 C；结果号唯一性仍在上面强制。
        ledger_field = "single_writeoff" if channel == "single" else "batch_writeoff"
        existing = member.get(ledger_field)
        if existing is not None:
            if existing.get("result_no") == result_no:
                detail.update(
                    ok=True,
                    idempotent=True,
                    code="IDEMPOTENT_MEMBER_CLAIM",
                    writeoff_no=existing.get("writeoff_no"),
                    owner=existing.get("owner"),
                    round_id=existing.get("round_id"),
                    reason="同一成员同一结果号重复投递，按原核销联幂等处理",
                )
                return detail
            reason = f"成员 {key} 在当前核销通道已有有效结果 {existing.get('result_no')}，不能再次核销"
            member["unhandled_reason"] = reason
            detail.update(code="MEMBER_ALREADY_WRITTEN_OFF", reason=reason)
            return detail

        cross_channel_existing = member.get("single_writeoff") if channel != "single" else member.get("batch_writeoff")
        cross_channel_rehandle = bool(cross_channel_existing and cross_channel_existing.get("result_no") != result_no)

        included_rounds = [
            round_record
            for rid in member.get("included_round_ids", [])
            if (round_record := self._find_round(batch, rid)) is not None
        ]
        active_round = included_rounds[-1] if included_rounds else None
        if round_id:
            requested_round = self._find_round(batch, round_id)
            if requested_round is not None and key in requested_round.get("member_ids", []):
                active_round = requested_round
        resolved_round = round_id or (active_round.get("round_id") if active_round else None)
        intersects_round = bool(active_round and active_round.get("seal_status") == "封批受理")

        sequence = len(batch.get("links", [])) + 1
        writeoff_no = f"WO-{self._batch_no(batch)}-{key}-{sequence:03d}"
        if channel == "single":
            owner = "单件服务接手" if not intersects_round else "单件确认与封批轮相交"
        elif channel == "recovery":
            owner = "原逐件联恢复"
        else:
            owner = "原批批量核销"

        link = {
            "writeoff_no": writeoff_no,
            "link_no": receipt.get("link_no") or member.get("item_link_no"),
            "batch_id": batch.get("id"),
            "batch_no": self._batch_no(batch),
            "member_id": key,
            "member_name": member.get("name", key),
            "result_no": result_no,
            "receipt_no": receipt.get("receipt_no"),
            "signature_value": receipt.get("signature_value", ""),
            "signed_at": receipt.get("signed_at", ""),
            "channel": channel,
            "owner": owner,
            "round_id": resolved_round,
            "intersects_sealed_round": intersects_round,
            "cross_channel_rehandle": cross_channel_rehandle,
            "same_number_supplement": receipt.get("same_number", False),
            "status": "已核销",
            "confirmed_at": now_text(),
        }
        batch.setdefault("links", []).append(link)
        if channel == "single":
            member["single_writeoff"] = link
            if not member.get("batch_writeoff"):
                member["status"] = "单件已核销"
        else:
            member["batch_writeoff"] = link
            member["status"] = "已核销"
        member["unhandled_reason"] = ""
        member.setdefault("writeoff_history", []).append(link)
        if active_round is not None:
            active_round["consumed"] = True

        detail.update(
            ok=True,
            code="WRITTEN_OFF",
            writeoff_no=writeoff_no,
            owner=owner,
            channel=channel,
            round_id=resolved_round,
            intersection=intersects_round,
            cross_channel_rehandle=cross_channel_rehandle,
            completed_count=self._batch_completed(batch),
            reason=f"已凭逐件核销联 {link['link_no']} 核销 {key}",
        )
        self._event(
            batch,
            "签名结果核销",
            f"成员 {key} 的结果号 {result_no} 已由{owner}领取，核销联 {writeoff_no}",
            member_id=key,
            result_no=result_no,
            writeoff_no=writeoff_no,
            owner=owner,
            round_id=resolved_round,
        )
        return detail

    def submit_results(self, batch: dict[str, Any], context: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        self._ensure_structure(batch)
        raw_receipts = (
            context.get("receipts")
            or context.get("results")
            or context.get("items")
            or context.get("回包明细")
            or context.get("核销明细")
        )
        if isinstance(raw_receipts, dict):
            raw_receipts = [raw_receipts]
        if not isinstance(raw_receipts, (list, tuple)):
            return None, "请提供 receipts 数组，每项至少包含 member_id 和 result_no"

        receipts = [normalize_receipt(item) for item in raw_receipts]
        if not receipts:
            return None, "签名回包明细为空，无法逐件核销"

        details: list[dict[str, Any]] = []
        accepted = 0
        rejected = 0
        for receipt in receipts:
            detail = self._consume_receipt(
                batch,
                receipt,
                channel=str(context.get("channel") or "batch"),
                round_id=context.get("round_id"),
            )
            details.append(detail)
            if detail.get("ok"):
                accepted += 1
            else:
                rejected += 1
            batch.setdefault("receipts", []).append(
                {**receipt, "processed_at": now_text(), "channel": "batch", "accepted": bool(detail.get("ok"))}
            )

        self._recount(batch)
        message = (
            f"批量逐件核销完成：受理 {accepted} 件、拒收 {rejected} 件；"
            f"批次完成数量={batch['完成数量']}，核销明细={batch['核销明细数']}"
        )
        self._event(
            batch,
            "提交签名回包",
            message,
            accepted=accepted,
            rejected=rejected,
            details=details,
        )
        batch["operation_result"] = {
            "at": now_text(),
            "action": "提交签名回包",
            "message": message,
            "accepted": accepted,
            "rejected": rejected,
            "details": details,
        }
        if accepted == 0:
            reasons = "；".join(
                str(detail.get("reason") or detail.get("code") or "核销失败") for detail in details
            )
            return None, f"{message}；未核销原因：{reasons}"
        return batch, message

    def confirm_member(self, batch: dict[str, Any], context: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        self._ensure_structure(batch)
        receipt_raw = context.get("receipt") if isinstance(context.get("receipt"), dict) else context
        default_member = context.get("member_id") or context.get("item_no") or context.get("member")
        receipt = normalize_receipt(receipt_raw, default_member=str(default_member) if default_member else None)
        if not receipt.get("member_id") and default_member:
            receipt["member_id"] = str(default_member).strip()

        detail = self._consume_receipt(
            batch,
            receipt,
            channel="single",
            round_id=context.get("round_id"),
        )
        self._recount(batch)
        batch["operation_result"] = {"at": now_text(), "action": "单件确认", "message": detail.get("reason", ""), "detail": detail}
        if not detail.get("ok"):
            return None, detail.get("reason", "单件结果确认失败")
        return batch, (
            f"单件 {receipt['member_id']} 已按真实回执 {receipt.get('receipt_no') or receipt['result_no']} 确认："
            f"{detail.get('writeoff_no')}，归属：{detail.get('owner')}"
        )

    # ------------------------------------------------------------------
    # 恢复与可办理清单
    # ------------------------------------------------------------------

    def reprocessable_members(self, batch: dict[str, Any]) -> list[dict[str, Any]]:
        """返回仍可重新办理的成员：未撤回且没有批次核销联。

        已被单件服务领取的同号结果仍保留全局领取记录；再次办理必须使用新的
        合法结果号，不能重复领取同一结果号。
        """
        result: list[dict[str, Any]] = []
        for member in batch.get("members", []):
            if member.get("status") == "已撤回" or member.get("batch_writeoff"):
                continue
            external = member.get("single_writeoff")
            result.append(
                {
                    "member_id": member["member_id"],
                    "name": member.get("name", member["member_id"]),
                    "status": member.get("status"),
                    "reason": (
                        f"已有单件结果 {external.get('result_no')} 被另一消费通道领取，原批尚无逐件核销联"
                        if external
                        else member.get("unhandled_reason") or "仍无有效批次结果，可重新办理"
                    ),
                    "blocked_result_no": external.get("result_no") if external else None,
                }
            )
        return result

    def restore_batch(self, batch: dict[str, Any], context: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        self._ensure_structure(batch)
        restored: list[dict[str, Any]] = []
        blocked: list[dict[str, Any]] = []
        consumed_packets = bool(context.get("consume_masked_packets", True))

        # 1) 先按已有原逐件核销联重写成员状态和批次数量，保证 A 等已核销件不重计。
        for member in batch["members"]:
            if member.get("batch_writeoff"):
                member["status"] = "已核销"
            elif member.get("single_writeoff"):
                member["status"] = "单件已核销"
            elif member.get("status") != "已撤回":
                member["status"] = "已受理" if member.get("acceptance") else "待签"

        # 2) 封批已受理但结果回包曾被遮蔽时，按实际回执补恢复；已被其他通道
        #    领取的结果号不会二次领取。
        if consumed_packets:
            for round_record in batch.get("rounds", []):
                for packet in round_record.get("masked_result_packets", []):
                    owner_batch, existing = self._find_result_claim(packet.get("result_no", ""))
                    if existing is not None:
                        blocked.append(
                            {
                                "round_id": round_record.get("round_id"),
                                "member_id": packet.get("member_id"),
                                "result_no": packet.get("result_no"),
                                "claimed_by": owner_batch.get("批次编号") if owner_batch else None,
                                "writeoff_no": existing.get("writeoff_no"),
                                "reason": "结果号已被领取，恢复时不得重复核销",
                            }
                        )
                        continue
                    detail = self._consume_receipt(
                        batch,
                        packet,
                        channel="recovery",
                        round_id=round_record.get("round_id"),
                    )
                    if detail.get("ok"):
                        restored.append(detail)
                    else:
                        blocked.append(detail)
                round_record["consumed"] = True

        self._recount(batch)
        reprocessable = self.reprocessable_members(batch)
        restore_result = {
            "at": now_text(),
            "restored_count": len(restored),
            "restored": restored,
            "blocked": blocked,
            "reprocessable": reprocessable,
            "completed_count": batch["完成数量"],
            "writeoff_detail_count": batch["核销明细数"],
            "total_members": len(batch.get("members", [])),
        }
        batch["restore_result"] = restore_result
        message = (
            f"已用原逐件联恢复批结果：批次完成 {batch['完成数量']} 件、核销明细 {batch['核销明细数']} 条；"
            f"仍可重新办理：{('、'.join(item['member_id'] for item in reprocessable)) or '无'}"
        )
        if blocked:
            message += f"；{len(blocked)} 条同号回执因唯一领取规则未重复入账"
        self._event(batch, "恢复批结果", message, **restore_result)
        return batch, message
