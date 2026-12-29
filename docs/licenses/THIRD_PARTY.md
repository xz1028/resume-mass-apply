# 第三方依赖许可证清单（THIRD_PARTY.md）

对照 `pyproject.toml` 的直接依赖。下表不替代各组件所附许可证。

| 依赖 | 版本要求 | 许可证 | 类型 | 备注 |
|------|---------|--------|------|------|
| fastapi | >=0.110 | MIT | 宽松 | Web 框架 |
| uvicorn | >=0.29 | BSD-3-Clause | 宽松 | ASGI 服务器 |
| python-multipart | >=0.0.9 | Apache-2.0 | 宽松 | 文件上传解析 |
| pydantic | >=2.6 | MIT | 宽松 | 数据校验 |
| pydantic-settings | >=2.2 | MIT | 宽松 | 配置管理 |
| sqlalchemy | >=2.0 | MIT | 宽松 | ORM |
| apscheduler | >=3.10 | MIT | 宽松 | 定时调度 |
| httpx | >=0.27 | BSD-3-Clause | 宽松 | HTTP 客户端（LLM 通道） |
| cryptography | >=42.0 | Apache-2.0 / BSD-3 | 宽松 | AES-256-GCM 加密 |
| [pypdf](https://pypi.org/project/pypdf/) | >=6,<7 | BSD-3-Clause | 运行时 | PDF 文字层 |
| [langgraph](https://github.com/langchain-ai/langgraph/blob/main/LICENSE) | >=1,<2 | MIT | 运行时 | 匹配工作流 |
| python-docx | >=1.1 | MIT | 宽松 | Word 解析 |
| structlog | >=24.1 | MIT / Apache-2.0 | 宽松 | 结构化日志 |
| prometheus-client | >=0.20 | Apache-2.0 | 宽松 | 监控指标 |
| playwright | >=1.40 | Apache-2.0 | 宽松 | 主包提供 Python 客户端与 JS，Node 可执行文件单独分发 |

## 构建范围

核对日期为 2026-12-28。[PyMuPDF](https://github.com/pymupdf/PyMuPDF) 仅用于开发测试与生成虚构示例输入，绿色包排除 fitz 和 pymupdf，运行时读取 PDF 使用 pypdf。项目不声明存在 wheel 商业豁免。

Vue 3 使用本地发行文件。可选的 sentence-transformers 和用户自选模型权重均未随包提供，使用前请核对模型许可。

## v1.2.0 可选组件

浏览器 ZIP 内含来自 Playwright 驱动的 Node.js 运行时和随附 LICENSE。Edge、Chrome 均不分发。语义 ZIP 内含 [BGE 中文模型](https://huggingface.co/BAAI/bge-small-zh-v1.5)、[Xenova 的 INT8 转换和分词器](https://huggingface.co/Xenova/bge-small-zh-v1.5/tree/75c43b069aac4d136ba6bc1122f995fedcfd2781)、ONNX Runtime、NumPy 与 Tokenizers。构建版本见 scripts/components/requirements.txt，第三方说明随组件提供。模型来源与版本核对日期为 2026-12-29。
