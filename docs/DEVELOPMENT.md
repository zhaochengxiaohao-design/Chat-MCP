# 开发与构建

两个原生应用入口位于 `apps/chatgpt/App.swift` 和 `apps/gemini/App.swift`。共用 `apps/shared/FolderUI.swift` 处理文件夹列表、原生选择器、保存冲突、后台组件安装、错误与窗口行为；各入口只持有自己的连接状态与操作。

ChatGPT 的文件夹行显示各自的批准方式。Swift 界面只通过本机控制器保存权限。服务在修改请求提交及执行时核对文件夹和权限，具体代码位于 `src/local_folders/chatgpt/edits.py`。构建时由 `scripts/draw_folder_icon.swift` 绘制各应用的多尺寸图标，并将 `.icns` 写入应用包。

Python 控制器和 CLI 同样分包。ChatGPT 使用 FastMCP 和隧道客户端；Gemini 的服务只使用标准库 stdio 适配器。两者共用 reader、storage、live_service，避免复制文件安全逻辑。共享层不导入任何平台控制器。

## 环境

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-build.txt -r requirements-test.txt
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python scripts/audit_source.py
```

`requirements-build.txt` 只锁定构建工具，`requirements-test.txt` 提供外部 MCP 测试客户端。ChatGPT 运行依赖在 `apps/chatgpt/requirements.txt`；Gemini 没有第三方运行包。源码开发还可以 `pip install .` 使用标准库服务，ChatGPT 服务需 `pip install '.[chatgpt]'` 并按完整锁定文件安装。

## 分别构建

```sh
.venv/bin/python scripts/build_macos.py --provider gemini --output-dir dist/gemini
.venv/bin/python scripts/build_macos.py --provider chatgpt --output-dir dist/chatgpt --tunnel-client /path/to/official/native/tunnel-client
```

构建需要 Apple Silicon Mac 和 Xcode Command Line Tools。`--work-dir` 可复用公共 Git 源码缓存；每个平台的冻结缓存位于独立子目录。构建器拒绝覆盖已有 app，避免覆盖仍在验收的成品。

每个 app 只冻结自己的入口，明确排除另一个平台模块。Gemini 还排除 MCP SDK、Pydantic、HTTP 客户端等 ChatGPT 依赖，且不复制隧道客户端和其许可。两者都包含独立 Python 与只运行固定只读命令的内置 Git。

Git 的源码版本和摘要固定在构建脚本。构建关闭网络传输、gettext、Perl、Python 和 GUI helpers，不从 Xcode 复制 Git 分发；成品包含完整对应源码、COPYING、原始来源与构建标志。Python、PyInstaller bootloader、运行包及所需原生库许可也随成品保留。

## 安装与运行

Swift 首次打开时按清单内容哈希将公共 Runtime 复制到各自 Application Support 的 Engines 目录。ChatGPT 使用 ChatGPTLocalFolders；Gemini 使用 GeminiLocalFolders。两个根目录均为 0700，私有设置为 0600。

Gemini 的 Start.command 直接指向它自己的稳定 Engine，不再额外复制一份运行时。准备时先用无资料读取的 initialize 请求完成首次启动检查，再启用权限，避免宿主握手期限受首次 macOS 可执行文件检查影响。

## MCP 工具

两个程序共用 13 个读取工具。文件与搜索包括 `list_projects`、`get_project_tree`、`read_file`、`search_code`、`search` 和 `fetch`。Git 查询包括 `git_status`、`git_diff` 和 `git_log`。源码查询包括 `find_symbol`、`find_references`、`get_dependencies` 和 `get_project_summary`。ChatGPT 另提供 `request_file_change` 和 `get_change_status`。

## 验证与发布

最终发布将桌面已验收的两份安装包归到同一个 Release。ChatGPT 3.2.0 对应 `aa1936b`，Gemini 3.0.1 对应 `402e859`。3.3.0 与 3.1.0 提高读取和修改预算：ChatGPT 单次读取 256 KiB、Gemini 512 KiB，可分页文件 8 MiB，ChatGPT 单文件修改 1 MiB。3.4.0 与 3.2.0 改到平台上限：ChatGPT 单次读写贴着 10 MiB 隧道，Gemini 单次读取约 100 万 token，文件可分页到 32 MiB。3.4.1 与 3.2.1 把这些预算收到 85%，避免顶到隧道和上下文上限。使用 `shasum -a 256 -c SHA256SUMS.txt` 核对下载文件。构建 ChatGPT 时，从 OpenAI 的隧道客户端发行页获取原生程序，并将上游 LICENSE 和 NOTICE 保留在下载位置。[隧道客户端发布页](https://github.com/openai/tunnel-client/releases/latest)

`verify_bundle.py` 校验签名、payload 哈希、Mach-O 依赖、最低系统版本、外部路径和冻结模块隔离。在没有 Python/Git 的 PATH 下，它会调用所有工具，检查越界、长连接暂停与恢复。ChatGPT 成品另用临时文件夹实测三档写入与本机 CLI 的审批闭环。Gemini 握手要求小于 4 秒。

发布前还需检查两款原生窗口、真实 ChatGPT/Gemini 宿主调用、独立配置修改不互相影响，以及源码、安装包和嵌入 Python 字节码的隐私扫描。SDK 或健康状态不代替宿主验收。

当前采用本地临时签名；正式分发应使用维护者自己的 Developer ID 及公证流程。构建脚本不读取或打包真实密钥、账户标识、授权目录、聊天链接、日志或原部署记录。
