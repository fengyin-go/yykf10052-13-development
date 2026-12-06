"""业务路由汇总：通用资源路由与批量签名专用路由共同分派到领域服务。"""
from __future__ import annotations

from app.routers import batch_sign, resource

ROUTERS = [resource, batch_sign]
