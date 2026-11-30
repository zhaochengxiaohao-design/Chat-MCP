# Chat-MCP · 本机文件夹

两个独立的 Mac 程序，让 ChatGPT 或 Gemini 按需读取你选择的本地文件夹。ChatGPT 3.1 还可以在普通 Chat 里新建、修改和删除文本文件，默认逐项交给你在 Mac 上批准。Gemini 3.0 提供只读查询。两者各自安装、配置和暂停。

| 程序 | 连接方式 | 包含的组件 | 配置位置 |
| --- | --- | --- | --- |
| ChatGPT 文件夹设置 | 用户自己的私有 MCP 隧道 | Python、MCP SDK、隧道客户端、内置 Git | `~/Library/Application Support/ChatGPTLocalFolders/` |
| Gemini 文件夹设置 | Gemini Mac 软件的本地 MCP / 任务模式 | Python 标准库服务、内置 Git | `~/Library/Application Support/GeminiLocalFolders/` |

两者都能独立运行，不需要源码、原安装项目目录、系统 Python、Homebrew、Git 或 Xcode。使用者可以只安装其中一个。Gemini 程序不包含 ChatGPT 控制器、MCP SDK、隧道客户端或 OpenAI 密钥。

## 下载与使用

在 Releases 选择自己需要的安装包：

- `ChatGPT-Folders-macOS-arm64.zip`：打开 ChatGPT 文件夹设置，选择文件夹，配置自己的隧道后连接。见 [ChatGPT 首次配置](docs/SETUP.zh-CN.md)。
- `Gemini-Folders-macOS-arm64.zip`：从 [v3.0.0](../../releases/tag/v3.0.0) 下载 Gemini，选择文件夹并启用，复制本机生成的命令到 Gemini 软件。无需 API 密钥。见 [Gemini 接入说明](docs/GEMINI.zh-CN.md)。

Gemini 在已检查的 Mac 版本中通过任务模式调用本地 MCP，首次需在软件中确认任务功能、Google 条款和所需权限。这个入口不等同于网页版、手机 App 或 Gemini CLI。

分享包默认没有授权目录、账户信息或密钥。ChatGPT 用户需要自己获取 Tunnel ID、运行密钥及工作区授权。Gemini 用户需要自己的 Gemini Mac 软件及其本地 MCP 入口。

## 从 2.1 升级

ChatGPT 版沿用原应用标识和数据目录，保留现有隧道设置。Gemini 版改用独立数据目录和连接命令，需要在新程序选择文件夹，再用新命令设置 Gemini 的本地连接。迁移时只转移原先允许的目录，不复制 ChatGPT 密钥。

升级后，在一个程序中增删目录或暂停，不会改变另一个程序。Mac 上已安装的 Gemini 连接如果仍使用旧命令，需要切换到新命令后再停用旧组件。详见 [迁移说明](docs/MIGRATION.zh-CN.md)。

## 代码组织

```text
apps/chatgpt/                  ChatGPT 原生界面与运行依赖锁定
apps/gemini/                   Gemini 原生界面；无第三方运行包
apps/shared/                   共用的原生文件夹界面、运行组件安装器
src/local_folders/chatgpt/      ChatGPT 控制器、CLI、FastMCP 适配器
src/local_folders/gemini/       Gemini 控制器、CLI、快速 stdio 入口
src/local_folders/reader.py     两者共用的只读查询核心
src/local_folders/storage.py    共用的安全配置、目录校验和版本冲突检查
src/local_folders/live_service.py  逐次权限检查
scripts/                       分别构建、验证与源码审计
```

入口和发行包分开，共用代码只处理文件选择、存储与只读查询。每个成品只冻结自己的控制器，构建验证会检查另一平台的模块未被打包。

## ChatGPT 修改文件

在 Mac 的「修改文件时」选择批准方式。「请求批准」逐项查看实际改动后保存。「帮我批准」自动处理普通文档的小改动，其余由你决定。「完全访问」直接执行所选范围内受支持的文本操作。已有连接升级后点「启用文件修改」，并在 ChatGPT 的插件详情中刷新工具。[操作示例和适用范围](docs/SETUP.zh-CN.md)

## 共用的读取工具

提供 13 个工具：`list_projects`、`get_project_tree`、`read_file`、`search_code`、`search`、`fetch`、`git_status`、`git_diff`、`git_log`、`find_symbol`、`find_references`、`get_dependencies`、`get_project_summary`。

每次调用读取当前磁盘并检查当前权限；暂停或撤销期间的查询结果会被丢弃。默认拒绝路径越界、符号链接、硬链接、凭据、隐藏文件、二进制和过大文件。Git 只运行固定内置查询，不执行项目代码或外部 helpers。符号和引用是 AST 定义或文本候选，不是完整语义调用图。

实际读取的内容会发送给调用它的 AI 服务。过滤不能识别所有私人信息，应选择愿意分享的具体目录。ChatGPT 另外提供 `request_file_change` 和 `get_change_status`。批准、拒绝及档位切换由本机程序处理。[安全边界](docs/SECURITY.md)

## 开发与构建

源码服务需要 Python 3.12+；构建需要 Apple Silicon Mac 与 Xcode Command Line Tools。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-build.txt -r requirements-test.txt
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python scripts/build_macos.py --provider gemini
.venv/bin/python scripts/build_macos.py --provider chatgpt --tunnel-client /path/to/official/native/tunnel-client
```

Gemini 的源码服务只用标准库；测试环境中的 MCP SDK 用来从外部检查协议，不会装进 Gemini 成品。ChatGPT 的完整依赖锁定在 `apps/chatgpt/requirements.txt`。从 [OpenAI 官方 release](https://github.com/openai/tunnel-client/releases/latest) 获取 ChatGPT 用的原生客户端，并保留 LICENSE / NOTICE。

构建器校验 Git 源码、编译只读查询所需的内置 Git，并随成品提供对应源码与许可。详见 [开发文档](docs/DEVELOPMENT.md) 与 [验证记录](docs/VALIDATION.md)。

当前成品面向 macOS 14+ Apple Silicon，使用本地临时签名，未做 Developer ID 签名或公证；未提供 Intel / Windows 构建。本项目为非官方工具，代码使用 MIT License，捆绑组件各自遵循上游许可。
