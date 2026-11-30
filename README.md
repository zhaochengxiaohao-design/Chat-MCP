# Chat-MCP · 本机文件夹

让 ChatGPT 或 Mac 版 Gemini 按需读取你在 Mac 上选定的文件夹。原生界面负责选择文件夹、保存和暂停读取；MCP 服务提供 13 个只读工具。

2.1 独立版包含 Python 解释器、MCP SDK、隧道客户端和只用于内置查询的 Git。使用者不需要安装 Python、Homebrew、Git 或 Xcode，也不需要保留本项目源码。首次打开后，程序会将后台组件复制到自己的应用数据目录。

这是独立的非官方工具。它通过 OpenAI Secure MCP Tunnel 连接用户自己的私有 ChatGPT 插件；不会自动替用户创建账户、隧道、密钥或插件。ChatGPT 的自定义 MCP 权限及平台隧道权限由 OpenAI 和所在工作区决定。

## 使用

在本仓库的 Releases 下载 `Chat-MCP-macOS-arm64.zip`，解压后打开其中的 `.app`。分享包默认没有任何人的连接设置或授权目录，每位使用者填写自己的信息。

### Gemini 软件

在程序顶部选择“Gemini”，添加资料文件夹，点击“保存并准备 Gemini”或“启用 Gemini 读取”。按弹出的步骤，在 Mac 版 Gemini 的“自定义 → 本地 MCP”中添加连接。Gemini 连接不使用 OpenAI 账户、隧道或 API 密钥，也不导出 ChatGPT 密钥。

需要 Gemini 软件自身提供本地 MCP 入口；在已检查版本中由“任务”模式调用，首次需要在 Gemini 确认任务功能和条款。不能用这条本地命令连接网页版、手机 App 或 Gemini CLI。首次接入、文件夹权限与启动问题见 [Gemini 软件接入说明](docs/GEMINI.zh-CN.md)。本机准备完成不代表 Gemini 已安装或能调用，必须实际试读验证。

### ChatGPT

1. 打开 `ChatGPT 文件夹设置.app`，点击“连接设置”，填写自己获取的 Tunnel ID 和运行密钥。
2. 添加允许读取的具体文件夹，点击“保存并连接”。
3. 在 ChatGPT 网页创建并安装指向同一个隧道的自定义 MCP 插件，建议命名“本机文件夹”。
4. 普通聊天里输入 `@`，选择“本机文件夹”，再提问：“列出我允许读取的文件夹”，或“读取这个项目的 README”。

获取每一项配置和首次连接的完整步骤见[新手配置教程](docs/SETUP.zh-CN.md)。隧道 ID 由用户自己的 OpenAI Platform 提供；运行密钥需要 **Tunnels Read + Use** 权限，不能使用他人的配置或把密钥填入 ChatGPT 插件认证表单。

Mac 需开机联网，连接不能暂停。关闭窗口后后台连接继续。程序不设置开机自启；重启 Mac 后打开程序并点击“开始连接”。更换文件夹后重新保存即可，不需要重新安装插件。

## 文件与隐私

应用包中只有程序和公共依赖。用户的文件夹列表、连接 ID 和运行密钥保存在 `~/Library/Application Support/ChatGPTLocalFolders/`，目录为 0700，设置和密钥文件为 0600。密钥不在命令参数、配置示例、日志或安装包中。后台组件放在该目录的 `Engines/` 内，与源代码位置和应用包的摆放位置无关。

工具只读，实际读取的内容会进入调用它的 ChatGPT 或 Gemini 上下文。两个入口共用文件夹列表，各自暂停；移除并保存后，两边均撤销该目录。每次调用重新检查权限，暂停或撤销期间的查询结果会被丢弃。只选择愿意分享的文件夹；默认过滤凭据、隐藏文件、依赖、构建产物和二进制。过滤和脱敏无法识别所有私人信息，不能代替用户选择范围。详见[安全边界](docs/SECURITY.md)。

仓库不包含任何使用者的文件夹列表、账户 ID、Tunnel ID、密钥、聊天链接、运行日志或部署记录。示例文件默认没有授权目录。

## 工具

`list_projects`、`get_project_tree`、`read_file`、`search_code`、`search`、`fetch`、`git_status`、`git_diff`、`git_log`、`find_symbol`、`find_references`、`get_dependencies`、`get_project_summary`。

每次查询读取当前磁盘，支持未提交的代码。返回路径、行号和修改时间；Git 查询禁用外部 diff、hooks、textconv 等辅助程序。符号与引用结果是 Python AST 定义或文本候选，不提供完整 LSP/语义调用图。Windows 和 linked worktree 暂不支持。

## 开发与构建

构建需要 Apple Silicon Mac、Python 3.12+ 与 Xcode Command Line Tools。成品面向 macOS 14+ Apple Silicon；实际最低版本须以打包依赖和发布验证结果为准。没有 Intel/Windows 构建。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-build.txt
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python scripts/build_macos.py --tunnel-client /path/to/official/native/tunnel-client
```

从 [OpenAI 官方 release](https://github.com/openai/tunnel-client/releases/latest) 获取原生 arm64 隧道客户端，连同上游 LICENSE 和 NOTICE 保留在一起；构建器也能识别本机已安装的 Homebrew 客户端包装脚本。构建器会下载并校验 Git 源码，用系统库编译只需的内置查询程序，并把完整对应源码和许可放入成品。不要从 Apple Command Line Tools 复制 Git 来分发。

构建与独立性验证细节见[开发文档](docs/DEVELOPMENT.md)及[本次验证记录](docs/VALIDATION.md)。构建产物在 `dist/`，不会进入 Git。发布包采用本地临时签名，没有 Apple Developer ID 签名或公证；向他人分发前应自行完成正式签名、公证和可信发布。

## 依据

[OpenAI Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels) · [ChatGPT 自定义 MCP](https://developers.openai.com/api/docs/guides/custom-mcp-server) · [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk)

本项目代码使用 MIT License。捆绑的 Git、Python、MCP SDK 和隧道客户端各自遵循上游许可，成品中包含对应声明。
