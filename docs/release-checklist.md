# macOS 与 Windows 发布检查清单

## 构建与发布

CI 在 macOS 26 Apple Silicon、macOS 15 Intel 和 Windows x64 分别安装 Python 3.12，运行 pytest 并验证实际安装包。拉取请求、主分支推送和手动构建只上传工作流产物。只有推送版本标签（例如 `v1.2.0`）才触发公开发行。标签必须匹配 pyproject.toml 的版本，且存在对应的 `docs/releases/v1.2.0.md`。三项构建均成功并复核校验值后，工作流才创建 Release。

## 单独构建组件

两种平台均先在仓库根目录用 Python 3.12 创建独立的 CPU 推理构建环境。这里的 python 为已激活的主构建环境。Windows 将第二条命令的解释器路径改成 `.worker-venv\Scripts\python.exe`。

```sh
python -m venv .worker-venv
.worker-venv/bin/python -m pip install --only-binary=:all: -r scripts/components/requirements.txt
```

随后执行下方主构建命令。脚本校验固定版本的模型及分词器，打包与当前客户端匹配的 Playwright 驱动和独立 ONNX 运行目录。构建机必须装有 Edge 或 Chrome。三个桌面包各自内置本次构建两份 ZIP 的大小、摘要及逐文件摘要。CI 从构建目录模拟离线下载并验证安装、自检、选岗、停用、启用和卸载。标签发布时附加六个 ZIP 和三个主安装包的校验值。不可混用不同次构建的文件。

## macOS 构建

准备匹配芯片架构的 macOS 15 或以上系统、Xcode 命令行工具和 Python 3.12。使用全新虚拟环境。Intel 构建在安装前执行 `export PIP_ONLY_BINARY=:all:`，选择提供对应架构预编译包的兼容版本。

```sh
python -m pip install -e '.[dev]' 'pyinstaller>=6.12,<7'
python scripts/build_macos.py --arch "$(uname -m)" --output-dir release/mac
cd release/mac
shasum -a 256 -c *.dmg.sha256
```

本机登录桌面时可加 `--with-menu` 验证 AppKit 菜单。CI 运行同一启动器的无菜单模式，测试时不打开默认浏览器。构建使用临时签名，不需要开发者证书。验证包括挂载只读 DMG、检查 Applications 快捷方式、复制到中文带空格的临时路径、卸载映像、核验启动器及后端架构和完整签名。应用在隔离用户目录中启动两次，检查本地端口、首页、演示岗位、AI 关闭分支、退出和密钥保留。另需人工核对下载后的系统安全提示、默认浏览器和菜单交互。

## Windows 本机构建

在目标提交的干净工作目录中，用 Python 3.12 x64 建立独立虚拟环境。以下步骤与 CI 使用同一个构建入口，适用于无法调整仓库工作流时的本机复验。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e ".[dev]" "pyinstaller>=6.12,<7"
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe scripts/build_release.py
```

默认输出目录为 `release/`。若已存在产物，可追加 `--output-dir release/1.2.0-rebuild` 指向新的空目录。构建不会删除已有文件，也不跳过测试。

## Windows 自动检查范围

- [ ] 全量 pytest 通过。ZIP 和 DMG 各不超过 60 MiB，Windows 解压目录不超过 300 MiB。
- [ ] 重新计算 ZIP 的 SHA256，与清单逐字核对。CI 再用 PowerShell 独立计算。
- [ ] 在含中文和空格的临时路径中解压成品，确认启动器、exe、前端、评测资源与许可文件齐备，`data/` 为空，未夹带数据库、日志、密钥或缓存目录。
- [ ] 启动解压后的 exe，访问回环地址，核对健康检查、首页、前端脚本、演示状态和非空决策列表。
- [ ] 在新演示库中完成一次 AI 关闭状态下的精排，确认 LangGraph 执行记录已生成。此检查不调用真实模型或招聘平台。

## 发布前人工核对

- [ ] 检查仓库、截图、视频、说明书和演示数据，确保没有真实简历、私人信息、凭据、密钥、运行数据或含敏感信息的日志。
- [ ] 对照本次依赖与随包文件复核 LICENSE、NOTICE 和第三方声明，核实实际适用的分发条款。
- [ ] 核对 README、用户指南、架构图、演示视频、海报及下载入口与本版本一致。
- [ ] 在未安装 Python 的干净 Windows x64 环境解压，双击 `start.bat`，记录就绪时间、浏览器打开情况、演示体验、退出演示与重启结果。
- [ ] 核实说明中已标明绿色包不内置 Node 驱动、浏览器或可选向量模型。自动测试不覆盖真实平台页面、真实投递、真实 AI 服务或独立机器上的双击启动。
