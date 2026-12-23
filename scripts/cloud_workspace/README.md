# 云端工作台适配器

这个可选模块提供两名受邀研究员使用的文字工作台，支持独立会话、任务领取、版本校验和 Word 下载。需要自行准备数据库、HTTPS 服务和可连接 Ollama 的任务进程。自建前请根据实际部署位置、处理方及保留规则核对登录页提示。

## 本地验证

在仓库根目录安装前端依赖后执行以下命令。测试在独立的 PGlite 数据库验证跨账号隔离、登录限制、并发和数据恢复。

```bash
cd scripts/cloud_workspace
npm ci
npm test
npm run build
```

页面产物在 `data/cloud-workspace/dist/`。本地联调时可在本目录运行 `node local.cjs`，再在仓库根目录的虚拟环境运行 `python scripts/cloud_workspace/worker.py --local`。联调服务器仅监听本机 3094，使用临时数据库和独立的随机凭据，重启后清空。只用虚构文本。

## 自建服务配置

- `schema.sql` 面向独立的 PostgreSQL 数据库，需要 `service_role`、`anon`、`authenticated` 三个角色。部署前把 `__STOP__` 替换为访问截止时间的 Unix 秒数。仅服务端可以调用 `h2yan_work`。脚本用于初始化新库。
- 将构建后的 `app.js` 和 `app.css` 与 `index.js`、`operations.js` 放在同一服务目录。用 `node index.js` 启动，端口为 9000。通过 HTTPS 网关提供访问，并按实际环境核对来源与转发头。不要在浏览器中配置服务端凭据。
- 服务端设置 `WORK_RPC_URL` 为数据库的完整 HTTPS RPC 地址，`WORK_DB` 为数据库服务凭据，`WORK_ORIGIN` 为网页的 HTTPS 来源（不带路径）。`WORK_A`、`WORK_B` 和 `WORK_MAC` 分别为两份独立随机邀请码与任务凭据的 SHA-256 小写十六进制摘要。各凭据应使用独立的强随机值。
- 在运行本机模型的主机上设置 `WORK_ENDPOINT` 为完整工作台 HTTPS 地址，`WORKER_TOKEN` 为对应 `WORK_MAC` 的原始任务凭据。运行 `python scripts/cloud_workspace/worker.py`。进程主动领取任务，无需向公网开放模型端口。
- 服务端和任务进程的 `WORK_STOP` 都要与数据库截止时间一致。截止后无法再访问，持久化数据仍需由管理员按保留规则管理。
