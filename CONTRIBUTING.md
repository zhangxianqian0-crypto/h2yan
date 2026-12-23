# 参与氢研

欢迎从一个具体的报告编写问题开始。提交前可先查阅[项目方向](docs/ROADMAP.md)、[系统架构](docs/ARCHITECTURE.md)和[行为准则](CODE_OF_CONDUCT.md)。

## 反馈问题或建议

在[反馈入口](https://github.com/zhangxianqian0-crypto/h2yan/issues/new/choose)选择「使用问题」或「功能建议」。请说明工作台版本、操作步骤、实际结果和希望看到的变化。使用虚构项目即可。安全问题请走[私密反馈](SECURITY.md)。

## 提交修改

1. 在自己的副本中创建分支，按[快速安装](README.md#start)准备 Python 环境。
2. 每次聚焦一个可验证的场景。例如，导出前另一页面修改了本章时，用户应看到版本冲突提示。
3. 对新行为补充测试。修改界面时检查桌面和 390 像素宽度，确认长标题、空白状态和错误提示仍可读。
4. 提交前运行下列检查。Pull Request 请说明改动、影响范围、验证结果和未覆盖的场景。

```bash
(cd backend && python -m pytest -q)
(cd frontend && npm ci && npm run build && npm run typecheck && npm run lint && npm test -- --run)
(cd scripts/cloud_workspace && npm ci && npm test && npm run build)
```

[GitHub Actions](https://github.com/zhangxianqian0-crypto/h2yan/actions/workflows/ci.yml)对主分支推送和合并请求执行上述检查。自动化检查不需要真实模型凭据，不会部署应用。需要测试本机模型时，使用[虚构项目](docs/WALKTHROUGH.md)另行验证，并注明实际使用的模型。

## 数据与权限

- 检查暂存区，排除环境文件、个人路径、邀请码、下载文件、报告正文和数据库。新增截图使用空账号或隔离的虚构数据。
- 账号归属必须由服务端验证。调整权限、删除逻辑或文件处理时，请补充跨账号隔离与失败恢复测试。
- 改动外部服务、费用、数据保留或数据库结构时，请说明确认方式、迁移步骤及如何恢复。
