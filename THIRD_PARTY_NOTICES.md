# 第三方组件说明

以下为主要依赖和运行工具的索引。实际版本见 [Python 依赖](backend/requirements.txt)、[前端锁文件](frontend/package-lock.json)和[云端适配器锁文件](scripts/cloud_workspace/package-lock.json)。各组件的完整许可和版权声明以对应版本随附文件为准。

| 用途 | 主要组件 |
| --- | --- |
| 工作台与交互 | [Next.js](https://github.com/vercel/next.js)、[React](https://github.com/facebook/react)、[Tailwind CSS](https://github.com/tailwindlabs/tailwindcss)、[Lucide](https://github.com/lucide-icons/lucide)、[Zod](https://github.com/colinhacks/zod) |
| API 与数据校验 | [FastAPI](https://github.com/fastapi/fastapi)、[Pydantic](https://github.com/pydantic/pydantic)、[HTTPX](https://github.com/encode/httpx)、[Uvicorn](https://github.com/encode/uvicorn) |
| 持久化与检索 | [SQLite](https://sqlite.org/)、[SQLAlchemy](https://github.com/sqlalchemy/sqlalchemy)、[Alembic](https://github.com/sqlalchemy/alembic)、[Chroma](https://github.com/chroma-core/chroma) |
| 文件解析与导出 | [python-docx](https://github.com/python-openxml/python-docx)、[pypdf](https://github.com/py-pdf/pypdf)、[olefile](https://github.com/decalage2/olefile) |
| 构建与测试 | [Vite](https://github.com/vitejs/vite)、[sharp](https://github.com/lovell/sharp)、[Vitest](https://github.com/vitest-dev/vitest)、[pytest](https://github.com/pytest-dev/pytest)、[PGlite](https://github.com/electric-sql/pglite) |

## 模型与独立服务

[Ollama](https://github.com/ollama/ollama) 需单独安装。[Qwen3](https://ollama.com/library/qwen3) 和 [BGE-M3](https://ollama.com/library/bge-m3) 由使用者另行下载。仓库不包含模型权重、第三方服务账号或套餐。接入外部服务前，请核对其许可、使用条款和数据处理范围。

第三方组件的许可仅适用于各自的组件。仓库当前未附加项目级许可证。
