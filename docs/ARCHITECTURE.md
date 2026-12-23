# 工作台如何生成一份报告

[返回首页](../README.md) · [操作演示](WALKTHROUGH.md) · [资料与隐私](../PRIVACY.md)

## 从草稿到交付

```mermaid
flowchart LR
    A[项目描述] --> B[保存草稿]
    B --> C[确认生成大纲]
    C --> D[核对项目字段和九章大纲]
    D --> E[编辑标题和小节]
    E --> D
    D --> F[确认大纲并锁定版本]
    F --> G[逐章生成]
    G --> H[按章审阅]
    H --> I[编辑或单章重写]
    I --> H
    H --> J[预览已保存的全文]
    J --> K[确认导出 Word]
```

章节修订和整份大纲修订分开保存。生成正文前确认当前大纲，生成后对单章进行编辑或重写。全文优化先展示建议，用户确认替换后写入新版本。导出时再次核对章节版本。

## 数据路径

```mermaid
flowchart TB
    subgraph Local[本机实例]
      T[文字工作台 3012] --> A[FastAPI 8012]
      L[资料工作台 3011] --> B[FastAPI 8011]
      A --> S[(文字工作台数据库)]
      B --> U[(资料工作台数据库与文件)]
      A --> Q[Ollama / Qwen3]
      B -->|关联资料| V[BGE-M3 与 Chroma 检索]
      V --> Q
    end
    B -->|未关联资料且用户确认外发| H[AIHubMix]
    subgraph Cloud[可选自建云端实例]
      W[受邀用户] --> G[HTTPS 工作台服务]
      G --> P[(PostgreSQL)]
      M[任务进程] -->|领取任务和回传结果| G
      M --> N[部署方设备上的 Qwen3]
    end
```

这三种运行方式可独立使用。云端适配器的任务进程通过出站请求领取任务，网页不持有数据库凭据。云端账号与两种本机工作台的账号相互独立。

## 代码入口

| 关注点 | 代码 |
| --- | --- |
| 从描述到提交 | [项目表单](../frontend/components/project-form.tsx) · [生成范围确认](../frontend/components/writing-confirm.tsx) |
| 编辑与审阅 | [大纲编辑](../frontend/components/outline-editor.tsx) · [章节工作区](../frontend/components/writer.tsx) · [全文预览](../frontend/components/book.tsx) |
| 账号和访问范围 | [请求代理](../frontend/proxy.ts) · [会话](../backend/app/workspace.py) · [角色](../backend/app/members.py) |
| 生成和引用 | [本机推理](../backend/app/services/local_model.py) · [基于资料撰写](../backend/app/services/grounded.py) · [资料管理](../backend/app/library.py) |
| 文件和历史版本 | [章节存储](../backend/app/chapter_store.py) · [导出记录](../backend/app/export_api.py) · [Word 排版](../backend/app/services/word.py) |
| 云端任务 | [运行说明](../scripts/cloud_workspace/README.md) · [任务进程](../scripts/cloud_workspace/worker.py) · [数据库结构](../scripts/cloud_workspace/schema.sql) |
