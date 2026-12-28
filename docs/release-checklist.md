# Windows x64 发布检查清单

## 1.0.0 构建和交付

目标为 `main` 的拉取请求、推送到 `main` 或 `master` 的提交，以及手动运行的 CI 都会在 Windows x64 上执行完整测试。通过后，CI 用 PyInstaller 6 打包，解压成品并运行本机冒烟测试。CI 只上传工作流产物，不创建公开 Release。

1. 记录发布提交 SHA，确认项目版本、应用版本与工作流产物名一致。发布时使用对应提交的成功构建。
2. 从该次 CI 下载 `resume-mass-apply-windows-x64-1.0.0`，解开外层归档，保留内层 `resume-mass-apply-green.zip` 原始字节。
3. 在这三个文件所在目录运行以下 PowerShell 命令，独立复核下载内容。

```powershell
$zip = 'resume-mass-apply-green.zip'
$hash = (Get-FileHash -Algorithm SHA256 $zip).Hash.ToLowerInvariant()
if ((Get-Content -Raw -Encoding ascii SHA256SUMS.txt).Trim() -cne "$hash  $zip") {
    throw 'SHA256 mismatch'
}
```

4. 核对目标提交、版本和授权后，将绿色包、`SHA256SUMS.txt` 与 `RELEASE_NOTES.txt` 一并附到对应版本。保留工作流链接、提交 SHA、文件大小与实际校验结果。

## Windows 本机构建

在目标提交的干净工作目录中，用 Python 3.12 x64 建立独立虚拟环境。以下步骤与 CI 使用同一个构建入口，适用于无法调整仓库工作流时的本机复验。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e ".[dev]" "pyinstaller>=6.12,<7"
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe scripts/build_release.py
```

默认输出目录为 `release/`。若已存在产物，可追加 `--output-dir release/1.0.0-rebuild` 指向新的空目录。构建不会删除已有文件，也不跳过测试。

## 自动检查范围

- [ ] 全量 pytest 通过。PyInstaller 的独立运行目录和 ZIP 各不超过 300 MiB。
- [ ] 重新计算 ZIP 的 SHA256，与清单逐字核对。CI 再用 PowerShell 独立计算。
- [ ] 在含中文和空格的临时路径中解压成品，确认启动器、exe、前端、评测资源与许可文件齐备，`data/` 为空，未夹带数据库、日志、密钥或缓存目录。
- [ ] 启动解压后的 exe，访问回环地址，核对健康检查、首页、前端脚本、演示状态和非空决策列表。
- [ ] 在新演示库中完成一次 AI 关闭状态下的精排，确认 LangGraph 执行记录已生成。此检查不调用真实模型或招聘平台。

## 发布前人工核对

- [ ] 检查仓库、截图、视频、说明书和演示数据，确保没有真实简历、私人信息、凭据、密钥、运行数据或含敏感信息的日志。
- [ ] 对照本次依赖与随包文件复核 LICENSE、NOTICE 和第三方声明，核实实际适用的分发条款。
- [ ] 核对 README、用户指南、架构图、演示视频、海报及下载入口与本版本一致。
- [ ] 在未安装 Python 的干净 Windows x64 环境解压，双击 `start.bat`，记录就绪时间、浏览器打开情况、演示体验、退出演示与重启结果。
- [ ] 核实说明中已标明绿色包不内置 Playwright、浏览器或可选向量模型。自动测试不覆盖真实平台页面、真实投递、真实 AI 服务或独立机器上的双击启动。
