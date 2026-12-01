# ChatGPT 程序

`App.swift` 是 ChatGPT 专用的原生入口，连接设置只包含自己的 Tunnel ID 与运行密钥。文件夹列表和暂停状态不影响 Gemini。

控制器与服务：`src/local_folders/chatgpt/`。依赖锁定：本目录 `requirements.txt`。界面共用 `apps/shared/FolderUI.swift`，只读核心共用 `src/local_folders/reader.py`。

`EditAccess.swift` 提供三档批准方式和本机审阅。服务侧的 `edit_files.py` 处理单文件操作，`edits.py` 处理权限、重试和审批队列。

构建：

```sh
.venv/bin/python scripts/build_macos.py --provider chatgpt \
  --output-dir dist/chatgpt \
  --tunnel-client build/tunnel-client/tunnel-client
```

成品：ChatGPT 文件夹设置.app / ChatGPT-Folders-macOS-arm64.zip。当前版本 3.4.3。使用者见 `docs/SETUP.zh-CN.md`。
