# 简历智能投递 · Resume Mass Apply

[![CI](https://github.com/xz1028/resume-mass-apply/actions/workflows/ci.yml/badge.svg)](https://github.com/xz1028/resume-mass-apply/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)

把不同平台的岗位放在一起，找出哪份简历有对应经历，确认后再投递。适合同时考虑多个方向、希望保留人工判断的求职者。默认本地运行，基础匹配无需 API Key。

[下载 macOS 和 Windows 版](https://github.com/xz1028/resume-mass-apply/releases/latest) · [早期版本演示](docs/video/workbench.mp4) · [用户指南](docs/user-guide.md) · [开发与接口](docs/developer-guide.md) · [排序评测](docs/ranking.md)

![选岗助手逐项核对岗位和简历证据](docs/assets/decision.png)

### v1.3 工作台

在侧栏选择浅色、深色或跟随系统。分栏查阅简历依据，批量对比同页岗位，切到精读核实要求。已选岗位按简历版本分组预览，逐组确认后才会投递。投递追踪提供按阶段查看的看板。

[深色工作台](docs/assets/workspace-dark.png) · [批量对比](docs/assets/compare.png) · [岗位精读](docs/assets/reading.png)

## 用一条岗位试试

| 系统 | 文件 | 启动方式 |
|---|---|---|
| macOS 15+ · Apple M 系列 | `macos-arm64.dmg` 结尾 | 拖入 Applications，双击打开 |
| macOS 15+ · Intel | `macos-x86_64.dmg` 结尾 | 拖入 Applications，双击打开 |
| Windows x64 | `resume-mass-apply-green.zip` | 解压后双击 `start.bat` |

Mac 版通过菜单栏图标管理本地服务，自动打开浏览器。采用临时签名，未获 Apple 公证。首次打开前请核对校验值，查看[安装、数据迁移和退出说明](docs/user-guide.md)。

打开「选岗助手」，搜索 Python，补充 JD，再切换简历版本。简历证据和缺口会跟着改变。查看清单时请核对实际平台和接收方。截图与视频均为合成资料和模拟投递。

桌面包提供演示、本地筛选、已有岗位分析及可选模型调用。**打开「组件管理」可分别安装 ONNX 中文语义匹配与 Playwright 浏览器驱动。** 主安装包上限 60 MiB，无须单独安装 Python。 真实招聘平台页面未经在线投递验证，请先人工核实。首次升级前备份整个 data 目录，旧版待确认任务需重新预览。

### 从源码运行

使用 Python 3.11 或 3.12，建议建立虚拟环境。在项目目录执行以下命令，再打开 http://127.0.0.1:8000/ 。

```sh
python -m pip install -e ".[dev]"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

想体验虚构数据，可在全新工作目录启动前设置 `RMA_DEMO_MODE=auto`。PowerShell 使用 `$env:RMA_DEMO_MODE="auto"`，macOS 或 Linux 使用 `export RMA_DEMO_MODE=auto`。单用户本地应用，不要公开部署。第三方模型可能收到简历与 JD 并产生费用，默认仅遮蔽手机和邮箱。

## 工作流程

```mermaid
flowchart LR
  A[平台岗位与手动补充 JD] --> B[按来源保存 / 同岗归组]
  C[PDF 与 DOCX 多版本简历] --> D[提取技能及原文]
  B --> E[硬条件检查与语义召回]
  D --> E
  E --> F[推荐版本与缺口]
  F --> G{按需 AI 精排}
  G -->|开启| H[LangGraph 校验与降级]
  H --> I[人工核对来源和版本]
  G -->|关闭| I
  I --> J[事务内复核额度与重复记录]
  J --> K[分平台执行与回执核实]
  K --> L[人工更正与效果分析]
```

- **选岗**。本地概念向量与规则联合排序，桌面版可选 BGE 中文 INT8。源码环境还可用 Sentence Transformers。明确冲突靠后，资料不足标为初估。查看必备项、加分项和证据所在的原句。
- **精排**。显式触发后对本页最多 10 项评分。校验格式与引用，失败时保留本地分。按版本、岗位、JD、模型及隐私配置隔离缓存。[工作流说明](docs/matching-intelligence.md)
- **投递**。保留默认简历批量勾选和条件圈选。选岗助手支持按单个岗位切换简历。BOSS 直聘只发起沟通或消息，不发送附件。结果不明时先核实，避免重复提交。
- **复盘**。按简历、平台、方向、本地分段和招呼语版本统计反馈。有效发送、已回复和面试口径见[用户指南](docs/user-guide.md)。

![求职反馈按投递平台分组](docs/assets/outcome.png)

## 技术栈

| 模块 | 实现 |
|---|---|
| 本地服务与前端 | Python、FastAPI、Uvicorn、Pydantic、Vue 3、原生 JavaScript/CSS |
| 档案和任务 | SQLite、SQLAlchemy、APScheduler、cryptography |
| 简历解析与选岗 | pypdf、python-docx、加权规则、离线概念向量、可选 ONNX Runtime 和 Sentence Transformers |
| AI 工作流 | LangGraph、HTTPX、OpenAI 兼容接口，按需启用 |
| 平台与可观测性 | Playwright（复用本机 Edge 或 Chrome）、structlog、Prometheus |
| 桌面与交付 | Swift/AppKit 菜单栏、PyInstaller、hdiutil、pytest、GitHub Actions |

## 如何复核

```sh
python -m pytest -q
python -m app.matching.evaluate
python -m app.ai.matching.evaluate
python scripts/verify_workbench.py
```

最后一项需本机 Chrome，使用临时演示库验证桌面和手机宽度，仅提交到模拟平台。双平台打包和安装验证见[发布清单](docs/release-checklist.md)。

| 离线方向 | 旧规则前 10 中的示范意向项 | 混合排序前 10 中的示范意向项 | 硬条件冲突数变化 |
|---|---:|---:|---:|
| AI | 3 | 7 | 1 → 0 |
| 电气 | 3 | 7 | 1 → 0 |
| 自动化 | 3 | 7 | 0 → 0 |

每份合成简历面对同一组 36 个虚构岗位。上表使用内置示范标签，不能推断真实用户偏好或面试率。另有 12 个模型协议样例，含故意构造的非法响应。可导出空白盲标表并导入独立标注与自有模型结果。[评测方法与限制](docs/ranking.md)

## 许可

Copyright 2026 xz1028 · [Apache-2.0](LICENSE) · [NOTICE](NOTICE) · [第三方组件说明](docs/licenses/THIRD_PARTY.md)
