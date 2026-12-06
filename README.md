# 签名网关

接收签名请求并按证书类型分配签名通道，核验签名结果、记录操作审计和证书轮换。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 证书管理 | `certificate` | 证书 | 证书编号、证书类型、颁发机构 |
| 签名通道 | `channel` | 通道 | 通道编号、通道类型、当前负载 |
| 签名请求 | `request` | 签名请求 | 请求编号、请求摘要、请求时间 |
| 签名结果 | `result` | 签名结果 | 结果编号、签名值、签名时间 |
| 轮换策略 | `rotate` | 轮换 | 轮换编号、旧证书号、新证书号 |
| 审计记录 | `audit` | 审计 | 审计编号、操作时间、操作类型 |
| 证书吊销 | `revoke` | 吊销 | 吊销编号、证书编号、吊销原因 |
| 签名策略 | `policy` | 策略 | 策略名称、算法类型、密钥长度 |
| 频率限制 | `throttle` | 频率 | 限制编号、请求上限、时间窗口 |
| 时间戳服务 | `timestamp` | 时间戳 | 时间戳编号、签章时间、时间戳令牌 |
| 批量签名 | `batch_sign` | 批量签名 | 批次编号、待签数量、完成数量；扩展成员、封批轮次、逐件核销联 |
| 证书链 | `chain` | 证书链 | 链编号、根证书号、中间证书 |
| 在线验证 | `ocsp` | 在线验证 | 验证编号、证书编号、验证时间 |
| 加密机状态 | `hsm` | 加密机 | 设备编号、运行状态、密钥槽数 |
| 密钥备份 | `backup` | 密钥备份 | 备份编号、备份日期、备份方式 |
| 租户隔离 | `tenant` | 租户 | 租户编号、租户名称、签章额度 |
| 异常告警 | `alert` | 告警 | 告警编号、告警类型、告警时间 |
| 批量签章 | `batch` | 批量签章 | 批次编号、任务数量、完成条数 |
| 链上存证 | `notarize` | 存证 | 存证编号、交易哈希、存证时间 |
| 额度管理 | `limit` | 额度 | 额度编号、日剩余量、月剩余量 |

## 批量签名逐件核销（B11 场景）

`batch_sign` 在通用批次字段之外维护嵌套台账：`members`（A/B/C 等待签成员）、
`rounds`（多选封批轮次与受理回包）、`links`（逐件核销联）和 `events`（审计轨迹）。

核心规则：

1. 登记批次时可通过 `data.members` 一次录入多个成员，`待签数量` 按成员数回写。
2. `封批` 只生成封批受理回包和逐件纳入关联；即使携带 `receipts` 并设置
   `mask_result_callback=true`，也只会把回包标记为遮蔽，不消费结果号。
3. `提交签名回包` / `批量核销` 接收 `data.receipts` 数组，对多条待签项逐件生成
   核销联；批次 `完成数量` 始终等于本批 `channel != "single"` 的核销明细数。
4. `单件确认` 可凭真实回执确认单个成员；若成员已纳入封批轮，会记录
   `intersects_sealed_round=true` 和实际领取通道，避免两条链路重复建账。
5. 同一 `result_no` 在所有 `batch_sign` 批次中只允许领取一个成员；重复投递同一
   核销联按幂等处理，换成员或跨批次复用则返回失败并记录冲突。
6. `撤回成员` 后成员状态为 `已撤回`；其回包会被拒收并写入明确原因，不进入完成数量。
7. `恢复批结果` 依据原逐件核销联重建计数，并可补恢复曾被遮蔽且尚未被领取的回执；
   已被其他通道领取的同号只记录拦截，不会二次领取。恢复后 `reprocessable` 只包含
   未撤回且没有批次核销联的成员。

通用动作接口仍可使用，扩展数据放在 `data`：

```bash
curl -s -X POST http://127.0.0.1:8000/api/batch_sign/1/actions \
  -H 'Content-Type: application/json' \
  -d '{"action":"封批","data":{"member_ids":["A","C"],"round_id":"R2","mask_result_callback":true}}'
```

也提供专用端点：

- `POST /api/batch_sign/{id}/members`
- `POST /api/batch_sign/{id}/members/withdraw`
- `POST /api/batch_sign/{id}/acceptances`
- `POST /api/batch_sign/{id}/seal`
- `POST /api/batch_sign/{id}/writeoffs`
- `POST /api/batch_sign/{id}/members/{member_id}/confirm`
- `POST /api/batch_sign/{id}/restore`
- `GET /api/batch_sign/{id}/trace`

上述端点同时提供 `/api/batch-sign/...` 连字符别名。前端进入“批量签名”模块时会
打开专用多选核销工作台，支持勾选成员、批量填写结果号、单件确认、遮蔽模拟和恢复。

验收测试：

```bash
cd backend
.venv/bin/pytest tests/test_batch_sign_writeoff.py -q
```

HTTP 端到端演练会启动后端并运行 `scripts/verify_b11_http.py`（脚本默认访问
`http://127.0.0.1:8000`，可用 `BASE_URL` 覆盖）。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
