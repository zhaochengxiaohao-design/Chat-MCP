# Chat-MCP independent folder tools

Two independent native macOS utilities let users select folders for ChatGPT or the Gemini Mac app. Each utility has its own entry point, settings, allowed roots, runtime and pause controls. ChatGPT retains its existing bundle ID and data directory; Gemini uses a separate bundle ID and GeminiLocalFolders directory. Gemini ships no ChatGPT controller, MCP SDK, tunnel client or OpenAI credentials.

Common code handles native folder selection, safe storage and 13 read-only queries. It must not couple either provider's lifecycle or settings. Public distributions start empty and include their own runtime, independent of source folders.

ChatGPT supports single-file create, replace and delete actions inside saved folders. On the Mac, each folder has its own choice of 请求批准, 帮我批准 or 完全访问. Default new folders to individual approval. Show the proposed content and destination, and distinguish pending requests from saved changes.

Audience: nontechnical users. Each window has one provider, one folder list and one primary action. No platform picker. First connection instructions remain separate from normal save, enable and pause operations. Never equate local readiness with a verified host call.
