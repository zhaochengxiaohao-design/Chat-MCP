# Chat-MCP · 本机文件夹

在 Mac 上选择文件夹，之后就可以在 ChatGPT 或 Gemini 中读取其中的文件。两个程序独立安装，各自保存文件夹授权。最终版适用于 macOS 14 及以上的 Apple Silicon Mac。[下载最终版](https://github.com/zhaochengxiaohao-design/Chat-MCP/releases/tag/v3.2.0-final)

| 程序 | 安装包 | 日常使用 | 接入说明 |
| --- | --- | --- | --- |
| ChatGPT 文件夹设置 3.2.0 | `ChatGPT-Folders-macOS-arm64.zip` | 在普通 Chat 读取、新建、修改和删除选定文件夹中的文本 | [ChatGPT 使用说明](docs/SETUP.zh-CN.md) |
| Gemini 文件夹设置 3.0.1 | `Gemini-Folders-macOS-arm64.zip` | 在 Gemini Mac 软件的任务模式中只读查询 | [Gemini 使用说明](docs/GEMINI.zh-CN.md) |

安装包内置运行组件。解压后双击所需的程序即可开始。首次安装时，ChatGPT 使用自己的 Tunnel ID 和运行密钥，Gemini 使用程序内「接入设置」生成的本地命令。已有连接的用户可替换旧应用，原有设置保存在各自的 Application Support 目录。[旧版迁移说明](docs/MIGRATION.zh-CN.md)

## ChatGPT 文件夹权限

保存文件夹后，点该文件夹行右侧的菜单选择档位。

- **请求批准**。逐项检查改动后保存。这是新增文件夹的默认档位。
- **帮我批准**。自动保存普通文档的小改动。代码、删除和较大改动等操作交由你批准。
- **完全访问**。直接执行该文件夹内受支持的文本操作，包括删除。

需要批准时，在 Mac 程序点「查看修改请求」，核对位置和新旧文字后决定。两个已选文件夹存在父子关系时，子文件夹中的改动使用子文件夹自己的档位。[访问范围与数据](docs/SECURITY.md)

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

源码服务使用 Python 3.12 及以上版本。构建需要 Apple Silicon Mac 和 Xcode Command Line Tools。最终版使用本地临时签名，源码采用 MIT License，捆绑组件许可随安装包提供。[构建步骤](docs/DEVELOPMENT.md) · [验证记录](docs/VALIDATION.md)
