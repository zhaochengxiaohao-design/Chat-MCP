# ChatGPT 程序

`App.swift` 是 ChatGPT 专用的原生入口，连接设置只包含自己的 Tunnel ID 与运行密钥。文件夹列表和暂停状态不影响 Gemini。

控制器与服务：`src/local_folders/chatgpt/`。依赖锁定：本目录 `requirements.txt`。界面共用 `apps/shared/FolderUI.swift`，只读核心共用 `src/local_folders/reader.py`。

构建：`python scripts/build_macos.py --provider chatgpt --tunnel-client /path/to/official/native/tunnel-client`。

成品：ChatGPT 文件夹设置.app / ChatGPT-Folders-macOS-arm64.zip。使用者见 `docs/SETUP.zh-CN.md`。
