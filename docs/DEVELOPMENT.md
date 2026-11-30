# 开发、打包与独立性

原生 SwiftUI 窗口调用内置的 `LocalFoldersAgent`。它是 PyInstaller onedir 成品，含 Python 与 MCP SDK；`serve` 模式使用官方 FastMCP。`manager.py` 只服务本机设置界面。`reader.py` 实现有边界的只读查询。

首次启动时，Swift 从应用包读取公共运行清单，把 Runtime 复制到 Application Support 下按内容哈希命名的 `Engines/` 目录。后台连接使用这个稳定目录中的组件，不依赖源码、构建虚拟环境、Homebrew Cellar 或 `.app` 当前的位置。更换机器时从空配置开始；不要复制他人的 Application Support。

构建脚本只读取源码与公共依赖，不读取 `.env`、实际 projects.json、connection.json 或现有运行密钥，不自动导入旧配置。已有用户迁移应在本机单独进行，不把迁移数据放进仓库或分发包。

## 构建

在 Apple Silicon Mac 安装 Python 3.12+ 与 Xcode Command Line Tools，创建虚拟环境并安装 `requirements-build.txt`，它会一并安装 `requirements-runtime.txt` 中验证过的依赖组合。从 OpenAI 官方 release 获取原生 arm64 tunnel-client，保留上游许可与 NOTICE。构建器可以识别已有 Homebrew wrapper，复制的是原生二进制。

```sh
.venv/bin/python scripts/build_macos.py --tunnel-client /path/to/native/tunnel-client
```

`--output-dir` 与 `--work-dir` 可指定独立构建目录。目标 app 已存在时构建器拒绝覆盖，应先选择新输出目录。Swift 与 Git 使用 macOS 14 部署目标；必须检查最终第三方 Mach-O 依赖和最低系统版本后再宣称支持范围。

Git 源码版本与 SHA-256 固定在构建脚本，编译关闭网络传输、gettext、Perl、Python 和 GUI helpers。程序只需 status、diff、log 等内置查询，不依赖外部 git 可执行文件。成品附带 Git 完整对应源码、COPYING、原始来源、校验值和构建标志。Python 包许可和 OpenAI 客户端许可也随包保留。

## 检查

```sh
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python scripts/audit_source.py
.venv/bin/python scripts/verify_bundle.py "dist/ChatGPT 文件夹设置.app"
git diff --check
```

verify_bundle 会验证签名、所有 payload 哈希和 Mach-O 动态库引用；在没有系统 Python/Git 的 PATH 下启动成品服务，调用全部 13 个工具，并检查路径越界被拒绝。它用临时样例目录和临时设置，不读取开发者的授权项目或真实密钥。

实际发布还应检查原生窗口、系统文件夹选择器、连接设置的无密钥/无效输入/保留已有密钥情况，以及已授权环境中的真实 ChatGPT 调用。只显示健康状态不应宣称普通 Chat 已验收。

## 发布

源码仅包含通用实现、测试、空示例与说明；构建产物和用户数据不提交。使用者不需要下载源码。未提供 Apple Developer ID 时，构建器只做本地临时签名；不能声称已经公证。正式分发应使用维护者自己的证书与公证流程。不要关闭 Gatekeeper 或 TLS 校验。
