<p align="center"><img src="./frontend/public/hydrogen-h.svg" width="66" alt="氢研标志"></p>

<h1 align="center">氢研 · 氢能可研报告工作台</h1>

<p align="center">先改大纲，再逐章撰写。研究员可以核对引用、比较版本，最后导出可编辑的 Word 初稿。</p>

<p align="center">
  <a href="https://github.com/zhangxianqian0-crypto/h2yan/actions/workflows/ci.yml"><img alt="自动化检查" src="https://github.com/zhangxianqian0-crypto/h2yan/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <img alt="Python 3.12" src="https://img.shields.io/badge/Python-3.12-306998">
  <img alt="Node.js 24 或 26" src="https://img.shields.io/badge/Node.js-24%20%2F%2026-40773d">
  <img alt="本机推理 Ollama" src="https://img.shields.io/badge/Ollama-本机推理-007d75">
</p>

<p align="center">
  <a href="./docs/WALKTHROUGH.md"><strong>看一份报告如何生成</strong></a> ·
  <a href="#start">快速安装</a> ·
  <a href="./docs/FAQ.md">常见问题</a> ·
  <a href="./PRIVACY.md">数据与隐私</a> ·
  <a href="https://github.com/zhangxianqian0-crypto/h2yan/issues/new/choose">反馈问题</a>
</p>

[![氢研的大纲编辑页，左侧核对项目资料，右侧逐项修改章节与小节](./docs/assets/edit.png)](./docs/WALKTHROUGH.md)

## 氢研适合谁

氢研面向编写和审阅氢能项目可行性研究报告的研究员。以园区绿氢项目为例，初稿里笼统的「项目概况」可以改成「园区绿电供应与用氢需求核查」。保存小节就能继续写，改标题无需再请求一次模型。

| 工作环节 | 你能做什么 |
| --- | --- |
| 整理需求 | 描述项目地点、规模和技术路线，存成草稿，核对提取结果 |
| 修订大纲 | 保留九章结构，编辑标题，增删或调整章内小节的顺序 |
| 撰写与复核 | 确认大纲后逐章生成，单独重写某一章，查看历史版本 |
| 资料溯源 | 在资料工作台关联文件，从引用返回原文，核对依据 |
| 审阅与交付 | 比较优化建议，选择是否采纳，预览全文并导出 Word |

> [!TIP]
> 想先了解效果？[图文演示](./docs/WALKTHROUGH.md)可以直接在 GitHub 阅读，无需登录工作台。截图来自虚构项目，示例中的数据和判断不可作为工程依据。

## 选哪个工作台

| 能力 | 本机文字工作台 | 资料工作台 | 自建云端工作台 |
| --- | --- | --- | --- |
| 适用场景 | 先用一段文字试写 | 有参考资料，需要逐项核对 | 受邀成员跨设备访问 |
| 大纲修订、分章写作、Word | 支持 | 支持 | 支持 |
| 关联资料与知识问答 | 不支持 | 支持 | 不支持 |
| 生成方式 | 本机 Qwen3 | 关联资料用本机模型，未关联时可确认使用 AIHubMix | 任务由部署方的模型设备处理 |
| 保存位置 | 本机独立目录 | 本机数据库与文件目录 | 部署方的 PostgreSQL 数据库 |
| 如何开始 | [本机启动](#start) | [启用资料工作台](#library) | [部署说明](./scripts/cloud_workspace/README.md) |

建议先运行本机文字工作台，不需要外部模型密钥。自建云端版本需要独立的数据库、HTTPS 服务和模型设备，仓库没有共享在线账号。

<details>
<summary><strong>复制一段虚构项目描述试写</strong></summary>

> 项目名称：澄湾园区绿氢示范项目，客户：澄湾能源研究院，建设地点为宁夏，拟采用碱性电解水制氢，计划年产绿氢两千吨。拟在园区就近消纳，需核实绿电供应和用水条件。以上为虚构项目。

点击「生成报告」并确认。先核对项目名称、客户、地点、规模和技术路线，再点「编辑大纲」。确认大纲后将锁定该版本并开始写作。报告为待审核的初稿，交付前请复核原始资料、技术参数、政策依据和投资测算。

</details>

<a id="start"></a>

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

<a id="library"></a>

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

## 项目文档

| 想了解的内容 | 入口 |
| --- | --- |
| 先看产品 | [图文演示](./docs/WALKTHROUGH.md) · [空白工作台](./workbench.png) · [常见问题](./docs/FAQ.md) |
| 理解实现 | [生成流程和系统架构](./docs/ARCHITECTURE.md) · [云端适配器](./scripts/cloud_workspace/README.md) |
| 管理资料 | [数据位置、传输与备份](./PRIVACY.md) · [安全问题反馈](./SECURITY.md) |
| 参与改进 | [路线图](./docs/ROADMAP.md) · [贡献指南](./CONTRIBUTING.md) · [行为准则](./CODE_OF_CONDUCT.md) · [第三方组件](./THIRD_PARTY_NOTICES.md) |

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
