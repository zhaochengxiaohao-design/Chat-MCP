# 开发与构建 · 逐步教程

这份文档按顺序覆盖：准备环境 → 跑测试 → 源码审计 → 分别构建两个 app → 成品验证 → 发布。每一步都给出命令和预期输出。

## 目录

- [0. 环境要求](#0-环境要求)
- [1. 获取源码](#1-获取源码)
- [2. 创建虚拟环境并安装依赖](#2-创建虚拟环境并安装依赖)
- [3. 运行测试](#3-运行测试)
- [4. 源码隐私审计](#4-源码隐私审计)
- [5. 构建 Gemini app](#5-构建-gemini-app)
- [6. 构建 ChatGPT app](#6-构建-chatgpt-app)
- [7. 成品验证](#7-成品验证)
- [8. 版本号与发布](#8-版本号与发布)
- [9. 代码结构与数据流](#9-代码结构与数据流)
- [10. MCP 工具清单](#10-mcp-工具清单)
- [11. 构建问题排查](#11-构建问题排查)

## 0. 环境要求

| 项目 | 要求 | 检查命令 |
| --- | --- | --- |
| 系统 | macOS 14+，Apple Silicon | `sw_vers`、`uname -m` 应为 `arm64` |
| 编译器 | Xcode Command Line Tools | `xcode-select -p` |
| Python | 3.12 或更新，建议用 Homebrew 或 python.org 的独立 Python | `python3 --version` |
| 磁盘 | 至少几 GB 空闲，用于 Git 源码、PyInstaller 和两个成品 | `df -h .` |
| 网络 | 首次构建需要下载 Git 源码；ChatGPT 另需隧道客户端 | —— |

> 不要用 `/usr/bin/python3`。Apple 自带的通常是 3.9，代码里的 `int | None` 语法会直接报错。

## 1. 获取源码

```sh
git clone https://github.com/zhaochengxiaohao-design/Chat-MCP.git
cd Chat-MCP
```

没有 git 时，也可以下载源码压缩包再解压。源码目录不包含安装包、虚拟环境或任何密钥。

## 2. 创建虚拟环境并安装依赖

```sh
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements-build.txt -r requirements-test.txt
```

三个依赖文件的分工：

| 文件 | 内容 | 谁需要 |
| --- | --- | --- |
| `requirements-build.txt` | PyInstaller、许可证工具 | 构建 app |
| `requirements-test.txt` | 外部 MCP 测试客户端 | 跑测试 |
| `apps/chatgpt/requirements.txt` | ChatGPT 运行时（MCP SDK 等） | 构建 ChatGPT 时自动读取 |

Gemini 没有第三方运行时依赖，只使用标准库。

只想以源码方式运行服务时：

```sh
.venv/bin/python -m pip install .
.venv/bin/python -m pip install '.[chatgpt]'
```

## 3. 运行测试

```sh
.venv/bin/python -m unittest discover -s tests -v
```

预期：全部通过，最后一行是 `OK`。当前版本 67 项，通常不到 1 分钟。测试覆盖：

- 文件边界、路径穿越、符号链接与硬链接、FIFO、超大文件。
- 脱敏、Git 查询不执行外部程序。
- 三档批准、拒绝/过期/撤销、重复提交、并发审批、版本冲突。
- 两个控制器互不读写对方设置，Gemini 在禁用 site-packages 时仍能启动。
- 读取窗口与分页：按 JSON 编码大小计费、超长行按 UTF-8 边界切分。

只跑某一组时：

```sh
.venv/bin/python -m unittest tests.test_reader tests.test_chatgpt_edits -v
```

## 4. 源码隐私审计

```sh
.venv/bin/python scripts/audit_source.py
```

预期：

```text
Source audit passed: 46 files; no deployment credentials, account IDs, private chat URLs or machine paths.
```

它会检查已跟踪和未忽略文件中的密钥形态、隧道 ID、账户标识、私人聊天链接和本机绝对路径。提交或分享前必须通过。

## 5. 构建 Gemini app

```sh
.venv/bin/python scripts/build_macos.py --provider gemini --output-dir dist/gemini
```

预期输出（末尾几行）：

```text
Gemini frozen handshake: 0.0xx s
gemini bundle passed signature, payload, native dependencies, provider isolation and all frozen tools, including live permission checks, without Python or Git on PATH.
.../dist/gemini/Gemini 文件夹设置.app
```

说明：

- 构建脚本会先准备内置 Git（首次需要下载并校验 `git-2.56.1.tar.xz`），再冻结 Python 运行时。
- `--work-dir` 默认是 `build/`。重复构建会复用 Git 源码缓存，但每个平台有独立的 PyInstaller 缓存。
- 输出目录里如果已经有同名 `.app`，脚本会拒绝覆盖，避免冲掉正在验收的成品。换一个 `--output-dir`，或先移走旧成品。

## 6. 构建 ChatGPT app

ChatGPT 需要额外的隧道客户端。准备步骤：

1. 从 [openai/tunnel-client releases](https://github.com/openai/tunnel-client/releases/latest) 下载 macOS arm64 原生程序。
2. 把二进制和上游 `LICENSE`、`NOTICE` 放在同一个目录，例如：

   ```text
   build/tunnel-client/
   ├── tunnel-client
   ├── LICENSE
   └── NOTICE
   ```

3. 确认有执行权限：`chmod +x build/tunnel-client/tunnel-client`。

然后构建：

```sh
.venv/bin/python scripts/build_macos.py \
  --provider chatgpt \
  --output-dir dist/chatgpt \
  --tunnel-client build/tunnel-client/tunnel-client
```

预期输出以：

```text
chatgpt bundle passed signature, payload, native dependencies, provider isolation and all frozen tools, including live permission checks, without Python or Git on PATH.
.../dist/chatgpt/ChatGPT 文件夹设置.app
```

构建脚本会：

- 只冻结 ChatGPT 入口，排除 Gemini 模块。
- 复制隧道客户端、其 LICENSE 与 NOTICE。
- 写入 MCP SDK 的运行数据与版本元数据。
- 重新签名所有原生组件，再计算 payload ID。
- 自动运行 `verify_bundle.py`。

## 7. 成品验证

`build_macos.py` 最后会自动跑一次。单独复验：

```sh
.venv/bin/python scripts/verify_bundle.py "dist/chatgpt/ChatGPT 文件夹设置.app"
.venv/bin/python scripts/verify_bundle.py "dist/gemini/Gemini 文件夹设置.app"
```

它会检查：

- 代码签名可验证，bundle 标识和版本正确。
- `runtime-manifest.json` 里每个文件的哈希与实际一致。
- 原生依赖只指向系统或包内路径，最低系统版本不高于 macOS 14。
- 冻结模块隔离：ChatGPT 不含 Gemini 控制器，Gemini 不含 MCP SDK、Pydantic、HTTP 客户端等。
- 在 PATH 里没有 Python 和 Git 的情况下，通过 MCP 客户端调用全部只读工具，验证越界被拒绝、暂停与恢复生效。
- ChatGPT 另用临时目录实测三档写入和本机 CLI 的审批闭环。

Gemini 还要求首次握手小于 4 秒，实测通常约 0.04 秒。

## 8. 版本号与发布

一次版本更新要同时改这些位置，保持四处一致：

| 位置 | 改什么 |
| --- | --- |
| `src/local_folders/__init__.py` | `__version__` |
| `pyproject.toml` | `version` |
| `scripts/build_macos.py` | 每个 provider 的 `version` 和 `build` |
| `src/local_folders/reader.py` | `CHATGPT` / `GEMINI` 的 `ReadBudget` 版本 |
| `README.md`、`docs/*.md` | 版本号与上限说明 |

`build` 是整数，每次出包递增，用来区分同版本号的不同构建。

发布前清单：

- [ ] `unittest discover` 全部通过。
- [ ] `audit_source.py` 通过。
- [ ] 两个 app 分别构建通过，`verify_bundle.py` 通过。
- [ ] 在真实 ChatGPT 插件和 Gemini 软件里各做一次读取验收。
- [ ] 检查两个原生窗口、暂停与恢复、互不影响。
- [ ] 源码、安装包和嵌入的 Python 字节码都做过隐私扫描。
- [ ] 记录 SHA-256，发布时提供 `SHA256SUMS.txt`。

```sh
shasum -a 256 dist/chatgpt/*.zip dist/gemini/*.zip > SHA256SUMS.txt
```

当前使用本地临时签名（ad-hoc）。正式分发应使用维护者自己的 Developer ID 并完成公证，否则用户会看到 Gatekeeper 拦截。

## 9. 代码结构与数据流

```text
apps/chatgpt/App.swift          ChatGPT 窗口、状态、连接设置表单
apps/chatgpt/EditAccess.swift   每文件夹档位、待批准列表、改动预览
apps/shared/FolderUI.swift      共用文件夹列表、选择器、保存冲突、后台组件安装
src/local_folders/reader.py     只读服务、窗口预算、脱敏、Git 查询、stdio 适配
src/local_folders/live_service.py  每次调用前读取权限并核对
src/local_folders/storage.py    私有设置读写、原子替换、revision
src/local_folders/chatgpt/      控制器、CLI、FastMCP 适配器、写入审批
src/local_folders/gemini/       控制器、CLI、快速 stdio 入口
scripts/                        构建、图标、验证、源码审计
tests/                          单元与集成测试
```

请求路径：

1. 原生窗口通过 `Backend.run(action, input:)` 调用同一个可执行文件的 CLI。
2. CLI 在 `snapshot` / `apply` / `save-and-start` 等动作间分派，结果以 JSON 返回。
3. `serve` 动作启动 stdio 服务；ChatGPT 走 FastMCP + 隧道，Gemini 走轻量 stdio 适配器。
4. 两者共用 `reader` 的查询和权限校验，平台目录只负责各自的凭据与启动方式。

## 10. MCP 工具清单

两个程序共用 13 个只读工具：

| 类别 | 工具 |
| --- | --- |
| 文件与搜索 | `list_projects`、`get_project_tree`、`read_file`、`search_code`、`search`、`fetch` |
| Git | `git_status`、`git_diff`、`git_log` |
| 源码查询 | `find_symbol`、`find_references`、`get_dependencies`、`get_project_summary` |

ChatGPT 另有两个工具：

- `request_file_change`：提交新建 / 替换 / 删除请求。
- `get_change_status`：查询请求结果。

新增工具时需要同步：工具定义、调用分派、权限检查、测试、两个使用说明里的工具表。

## 11. 构建问题排查

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| `TypeError: unsupported operand type(s) for \|` | 用了 Python 3.9/3.10 | 换 3.12+ 的 Python 重建虚拟环境 |
| `Output app already exists` | 输出目录已有同名 `.app` | 换 `--output-dir`，或先移走旧成品 |
| `Put the upstream LICENSE next to the downloaded tunnel-client binary` | 缺少 LICENSE | 把 LICENSE 与 NOTICE 放到二进制旁边 |
| Git 源码下载失败 | 网络受限 | 手动下载 `git-2.56.1.tar.xz` 放到 `build/`，校验值须为脚本里的 SHA-256 |
| `xcrun: error` 或找不到 `swiftc` | 没装 Command Line Tools | `xcode-select --install` |
| PyInstaller 提示没有 `conda-meta` | 在 conda 环境上又建了 venv | 只是警告，可继续；确认使用的是该虚拟环境 |
| 测试很慢或 CPU 占满 | 超大文本触发了回溯 | 确认脱敏正则仍是 `{0,80}` 有界写法；缩小测试样本 |
| 成品打开即退出 | 架构或签名问题 | 用 `verify_bundle.py` 复验；确认是 arm64、macOS 14+ |
| 用户在旧进程上看到旧行为 | 新版替换了 `.app`，但后台 Engines 还是旧的 | 完全退出并重新打开程序，让它复制新组件 |

构建脚本不会读取或打包真实密钥、账户标识、授权目录、聊天链接、日志或原部署记录。如果构建产物里出现这些内容，先停下来排查，不要发布。
