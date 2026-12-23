# 氢研 · 氢能可研报告工作台

从一段项目描述开始，先校对九章大纲，再逐章撰写、核对引用、修订和导出 Word。大纲可以直接编辑，单章可以独立重写，修改一处无需重新生成整份报告。

![氢研工作台，含新建报告输入区和最近报告列表](./workbench.png)

## 写一份报告

1. 在「新建报告」填写项目名称、地点、建设规模和技术路线。信息暂缺时可以先存为草稿。
2. 点击「生成报告」，确认后检查提取的项目信息。修改章节标题，增删或调整小节，保存大纲。
3. 确认大纲后逐章撰写。可手动修订、查看历史版本，或只重试需要调整的章节。
4. 打开「预览全文与导出」。可直接导出 Word，也可先查看优化建议，核对后再替换原文。

**示例输入**

> 虚构项目。宁夏某工业园区拟建设风光互补制氢站，采用碱性电解水制氢，计划年产绿氢 2,000 吨，供园区就近使用。请比较绿电供应方案，列出需要核实的用水条件、设备利用小时数和下游用氢需求。

报告是待审核的初稿。技术参数、政策依据、投资测算和引用原文需要由研究人员复核。

## 在自己的电脑运行

以下步骤适用于 macOS。准备 Python 3.12、Node.js 24 或 26、npm 和 Ollama。首次安装需要联网下载依赖和模型。请在独立目录中运行，避免复用其他实例的数据。

### 1. 安装

```bash
git clone https://github.com/zhangxianqian0-crypto/h2yan.git
cd h2yan
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
ollama pull qwen3:4b-instruct-2507-q4_K_M
```

确保 Ollama 已启动，可在本机 11434 端口提供服务。

### 2. 启动本机文字工作台

```bash
python scripts/internal_preview.py --build
```

首次启动会安装前端依赖并构建页面。待工作台就绪后保持终端打开。在第二个终端进入同一个 `h2yan` 目录运行以下命令。

```bash
.venv/bin/python scripts/internal_preview.py reader_a
```

浏览器会打开[登录页](http://127.0.0.1:3012/login)。在个人邀请码框按 ⌘V，阅读使用范围并勾选，点击「进入工作台」。另一名研究员可使用 `reader_b`。邀请码由本机随机生成，仅用于此实例。

这个模式只处理文字，使用本机模型，不需要外部 API 密钥。草稿、报告和邀请码保存在 `data/internal-preview/`。在第一个终端按 Control+C 停止，下次运行 `python scripts/internal_preview.py` 即可。更新前端源码后请重新加上 `--build`。

### 3. 使用资料库和团队角色（可选）

有资料需要检索、引用或问答时，启动独立的资料工作台。

```bash
ollama pull bge-m3:latest
python scripts/workspace.py --open
```

在另一个终端的仓库根目录运行 `.venv/bin/python scripts/workspace.py lin`，再回到[资料工作台](http://127.0.0.1:3011/login)粘贴邀请码。研究员账号为 `lin`、`chen`，资料管理和团队管理账号分别为 `admin`、`super`。本机操作系统账户应由可信管理员控制。两个工作台的账号、数据库和文件相互独立。

- 在知识库中上传资料并关联到报告，检索和写作使用本机 BGE-M3 和 Qwen3。
- 未关联资料时，资料工作台可使用 AIHubMix。需要此功能时运行 `python scripts/configure.py --aihubmix`，按提示输入个人密钥。它只写入 `backend/.env`。请核对页面上的发送内容、跨境处理和费用后再确认，实际费用以服务商账单为准。
- 仅需本机文字生成时请使用 3012 端口。两个启动脚本均仅监听本机地址。不要将数据库、资料、报告、日志、邀请码或环境配置提交到代码仓库。

## 代码与验证

| 目录 | 内容 |
| --- | --- |
| `frontend/` | Next.js 工作台、报告编辑、全文预览、知识库和团队管理 |
| `backend/` | FastAPI、SQLite 迁移、模型调用、资料检索、版本记录和 Word 导出 |
| `scripts/` | 工作台启动和本机配置 |
| [`scripts/cloud_workspace/`](scripts/cloud_workspace/) | 可选的 PostgreSQL 云端任务接口、页面构建和独立任务进程 |

在已激活 Python 虚拟环境的仓库根目录运行以下命令。

```bash
(cd backend && python -m pytest -q)
(cd frontend && npm ci && npm run build && npm run typecheck && npm run lint && npm test -- --run)
(cd scripts/cloud_workspace && npm ci && npm test && npm run build)
```

自动化测试使用独立数据和模拟模型响应。验证真实生成效果时，可在本机文字工作台输入上面的虚构项目，核对大纲后再继续。

GitHub 提供可自行运行的源代码。仓库不包含已经开通的在线服务、登录凭据、用户报告或云资源。应用需要后端和模型，无法单独作为 GitHub Pages 静态网站运行。
