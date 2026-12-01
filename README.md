# Chat-MCP · 本机文件夹

在 Mac 上选一个文件夹，ChatGPT 或 Gemini 就能读到里面**当前**的文本；ChatGPT 还可以按你逐项批准的规则新建、修改和删除文本文件。两个程序互相独立，各自保存授权。

- 文件留在本机，不上传到网盘，也没有第三方中转服务器。
- 安装包自带运行环境，不需要系统 Python、Homebrew、Git 或 Xcode。
- 适用于 macOS 14 及以上、Apple Silicon（M 系列）Mac。

## 两个程序

| 程序 | 当前版本 | 能做什么 | 怎么接 |
| --- | --- | --- | --- |
| ChatGPT 文件夹设置 | 3.4.3 | 读取；按文件夹分别批准新建、替换、删除 | 需要 OpenAI 隧道和运行密钥，再在 ChatGPT 安装自定义 MCP 插件 |
| Gemini 文件夹设置 | 3.2.3 | 只读读取 | 不需要密钥，把程序生成的本地命令加入 Gemini 的「本地 MCP」 |

安装包由 `scripts/build_macos.py` 在本机生成，不随源码提交。[构建步骤](docs/DEVELOPMENT.md)

## 5 分钟开始

### ChatGPT

1. 打开程序，点「连接设置…」，填写 OpenAI 隧道 ID 和运行密钥，点「保存连接设置」。
2. 点「开始连接」，等到状态显示「本机连接正常」。
3. 点「添加文件夹」，只选择愿意让 ChatGPT 读取的具体文件夹，点「保存并启用」。
4. 在 [ChatGPT 插件页](https://chatgpt.com/plugins) 添加自定义 MCP 服务器：连接方式选「隧道」，填同一个隧道 ID，身份验证选「无需身份验证」，然后安装。
5. 新开普通聊天，输入 `@`，选择「本机文件夹」，先让它读一个测试文本。

完整步骤、每个按钮的位置和验收话术见 [ChatGPT 使用说明](docs/SETUP.zh-CN.md)。

### Gemini

1. 打开程序，点「添加文件夹」，选择愿意分享的文件夹，点「保存并启用」。
2. 点「接入设置…」，点「复制连接命令」。
3. 在 Gemini：设置 → 个性化智能服务 → 关联的应用 → 管理 → 自定义 → 本地 MCP，名称填「本机文件夹」，命令粘贴刚复制的内容。
4. 默认保持全文件访问关闭，按提示完成关联。
5. 在 Gemini 输入 `@`，选择「本机文件夹」，让它列出已允许的文件夹。

完整步骤、权限提示和排错见 [Gemini 使用说明](docs/GEMINI.zh-CN.md)。

## 读取与写入上限

| 项目 | ChatGPT 文件夹设置 | Gemini 文件夹设置 |
| --- | --- | --- |
| 单次工具返回 | 隧道的 85%，约 8.45 MiB | 850,000 token |
| 单个文件可分页读取到 | 27.2 MiB | 27.2 MiB |
| 单个文件可写入到 | 27.2 MiB | 不支持写入 |
| 一次修改请求的原文 + 新文 | 隧道的 85% | 不支持写入 |
| 搜索与符号查找扫描 | 1 MiB 以内的文件 | 1 MiB 以内的文件 |
| 单次请求最多行数 | 212,500 行 | 212,500 行 |

数值按 UTF-8 编码后的实际大小计算。引号、反斜杠多的文件会先停下，避免响应超过隧道被丢弃。文件比一次返回更大时，用 `read_file` 返回的 `next_line`、`next_offset` 继续读；[使用说明](docs/SETUP.zh-CN.md#10-读写上限与分页) 里有可直接照抄的提示词。

## 安全边界

- 只读或写入你明确选中的文件夹；隐藏文件、密钥文件、二进制、链接、应用包和两个程序的私有设置目录默认不可访问。
- ChatGPT 的写入逐项绑定文件内容、位置和权限；替换与删除要先读取并核对 SHA-256。
- 运行密钥只保存在本机应用数据目录，权限 0600，不进入命令行参数、安装包或源码。
- 服务不提供 Shell、不运行项目代码、不做 Git 提交、不批量删除目录。

完整说明见 [访问范围与数据](docs/SECURITY.md)。

## 文档

| 文档 | 适合谁 | 内容 |
| --- | --- | --- |
| [ChatGPT 使用说明](docs/SETUP.zh-CN.md) | 日常使用者 | 从安装到验收的逐步教程、上限、提示词模板、故障排查 |
| [Gemini 使用说明](docs/GEMINI.zh-CN.md) | 日常使用者 | 接入 Gemini 的逐步教程、权限处理、排错 |
| [迁移说明](docs/MIGRATION.zh-CN.md) | 从合并版升级的人 | 两个独立程序的迁移步骤与回退 |
| [访问范围与数据](docs/SECURITY.md) | 想弄清边界的人 | 授权模型、写入时间线、密钥与数据位置、不能防什么 |
| [开发与构建](docs/DEVELOPMENT.md) | 开发者 | 环境、测试、分别构建两个 app、验证与发布 |
| [验证记录](docs/VALIDATION.md) | 复核者 | 每个版本的测试与实测结果 |

## 代码组织

```text
apps/chatgpt/                  ChatGPT 原生界面与运行依赖锁定
apps/gemini/                   Gemini 原生界面；无第三方运行包
apps/shared/                   共用的原生文件夹界面、运行组件安装器
src/local_folders/chatgpt/      ChatGPT 控制器、CLI、FastMCP 适配器
src/local_folders/gemini/       Gemini 控制器、CLI、快速 stdio 入口
src/local_folders/              共用的只读查询、配置和权限校验
scripts/                       构建、图标生成、成品验证和源码审计
tests/                         读取、权限和独立程序的测试
```

## 开发与构建

源码服务使用 Python 3.12 及以上版本。构建需要 Apple Silicon Mac 和 Xcode Command Line Tools；两个 app 分别构建，互不包含对方的运行时。最终版使用本地临时签名，源码采用 MIT License，捆绑组件许可随安装包提供。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-build.txt -r requirements-test.txt
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python scripts/audit_source.py
```

详细命令、ChatGPT 隧道客户端的准备方式和发布检查见 [构建步骤](docs/DEVELOPMENT.md)。
