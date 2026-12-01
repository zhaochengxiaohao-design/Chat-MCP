# Gemini 程序

`App.swift` 是 Gemini 专用的原生入口，不显示 ChatGPT 设置。拥有独立的 GeminiLocalFolders 配置、目录授权与暂停状态。

控制器与标准库 stdio 服务：`src/local_folders/gemini/`。没有第三方 Python 运行依赖，不打包 ChatGPT 控制器、MCP SDK、隧道客户端或 OpenAI 凭据。

构建：

```sh
.venv/bin/python scripts/build_macos.py --provider gemini --output-dir dist/gemini
```

构建验证从外部使用官方 MCP SDK，不会把它装进成品。

成品：Gemini 文件夹设置.app / Gemini-Folders-macOS-arm64.zip。当前版本 3.2.3。使用者见 `docs/GEMINI.zh-CN.md`。
