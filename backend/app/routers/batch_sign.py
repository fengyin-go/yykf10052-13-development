"""批量签名专用端点：把多选成员、封批、逐件核销和恢复操作暴露为清晰契约。

这些端点仍是薄路由：参数归一化、状态流转、唯一性和计数校验全部在
``BatchSignService`` 中完成。通用动作端点 ``POST /api/batch_sign/{id}/actions``
也支持同样的 ``data`` 载荷，并兼容顶层扩展字段。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from app.schemas import ActionResult
from app.services import service_for

router = APIRouter(tags=["批量签名逐件核销"])

service = service_for("batch_sign")


def _payload_data(payload: dict[str, Any]) -> dict[str, Any]:
    """接受 ``{"data": {...}}`` 或直接把领域字段放在请求体顶层。"""
    nested = payload.get("data")
    if isinstance(nested, dict):
        return dict(nested)
    return dict(payload or {})


def _dispatch(batch_id: int, action: str, data: dict[str, Any]) -> ActionResult:
    if service is None:  # pragma: no cover - 注册表始终包含该模块
        raise HTTPException(status_code=500, detail="批量签名服务未注册")
    entry, message = service.run_action(batch_id, action, data or {})
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.get("/api/batch_sign/{batch_id}/trace", response_model=dict[str, Any])
@router.get("/api/batch-sign/{batch_id}/trace", response_model=dict[str, Any])
def batch_trace(batch_id: int) -> dict[str, Any]:
    entry = service.get_entry(batch_id) if service else None
    if entry is None:
        raise HTTPException(status_code=404, detail=f"批量签名 {batch_id} 不存在或已归档")
    return entry


@router.post("/api/batch_sign/{batch_id}/members", response_model=ActionResult)
@router.post("/api/batch-sign/{batch_id}/members", response_model=ActionResult)
def add_members(batch_id: int, payload: dict[str, Any]) -> ActionResult:
    return _dispatch(batch_id, "登记成员", _payload_data(payload))


@router.post("/api/batch_sign/{batch_id}/members/withdraw", response_model=ActionResult)
@router.post("/api/batch-sign/{batch_id}/members/withdraw", response_model=ActionResult)
def withdraw_members(batch_id: int, payload: dict[str, Any]) -> ActionResult:
    return _dispatch(batch_id, "撤回成员", _payload_data(payload))


@router.post("/api/batch_sign/{batch_id}/acceptances", response_model=ActionResult)
@router.post("/api/batch-sign/{batch_id}/acceptances", response_model=ActionResult)
def accept_members(batch_id: int, payload: dict[str, Any]) -> ActionResult:
    return _dispatch(batch_id, "登记受理联", _payload_data(payload))


@router.post("/api/batch_sign/{batch_id}/seal", response_model=ActionResult)
@router.post("/api/batch-sign/{batch_id}/seal", response_model=ActionResult)
def seal_batch(batch_id: int, payload: dict[str, Any]) -> ActionResult:
    return _dispatch(batch_id, "封批", _payload_data(payload))


@router.post("/api/batch_sign/{batch_id}/writeoffs", response_model=ActionResult)
@router.post("/api/batch-sign/{batch_id}/writeoffs", response_model=ActionResult)
def submit_writeoffs(batch_id: int, payload: dict[str, Any]) -> ActionResult:
    return _dispatch(batch_id, "批量核销", _payload_data(payload))


@router.post(
    "/api/batch_sign/{batch_id}/members/{member_id}/confirm",
    response_model=ActionResult,
)
@router.post(
    "/api/batch-sign/{batch_id}/members/{member_id}/confirm",
    response_model=ActionResult,
)
def confirm_member(batch_id: int, member_id: str, payload: dict[str, Any]) -> ActionResult:
    data = _payload_data(payload)
    data.setdefault("member_id", member_id)
    receipt = data.get("receipt")
    if isinstance(receipt, dict):
        receipt.setdefault("member_id", member_id)
    return _dispatch(batch_id, "单件确认", data)


@router.post("/api/batch_sign/{batch_id}/restore", response_model=ActionResult)
@router.post("/api/batch-sign/{batch_id}/restore", response_model=ActionResult)
def restore_batch(batch_id: int, payload: dict[str, Any]) -> ActionResult:
    return _dispatch(batch_id, "恢复批结果", _payload_data(payload))
