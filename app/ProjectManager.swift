import SwiftUI
import AppKit
import Combine
import UniformTypeIdentifiers

struct ProjectEntry: Codable, Identifiable, Equatable, Sendable {
    var id: String
    var name: String
    var root: String
    var exclude: [String]
}

struct ConnectionState: Codable, Sendable {
    var known: Bool
    var running: Bool
    var connected: Bool
    var mode: String
    var live: Bool
    var ready: Bool
    var polling: Bool
    var pid: Int?
    static let stopped = ConnectionState(known: false, running: false, connected: false, mode: "stopped", live: false, ready: false, polling: false)
}

struct BackendReply: Decodable, Sendable {
    let ok: Bool
    let projects: [ProjectEntry]?
    let revision: String?
    let connection: ConnectionState?
    let message: String?
    let chatgpt_setup: ChatGPTSetup?
    let connection_settings: ConnectionSettings?
    let gemini: GeminiState?
}

struct GeminiState: Decodable, Sendable {
    var prepared: Bool
    var enabled: Bool
    var directory: String
    var command: String
    var project_count: Int
    static let empty = GeminiState(prepared: false, enabled: false, directory: "", command: "", project_count: 0)
}

struct ChatGPTSetup: Decodable, Sendable {
    var known: Bool
    var plugin_created: Bool
    var verified: Bool
    static let unknown = ChatGPTSetup(known: false, plugin_created: false, verified: false)
}

struct ConnectionSettings: Decodable, Sendable {
    var tunnel_id: String
    var key_configured: Bool
    var configured: Bool
    static let empty = ConnectionSettings(tunnel_id: "", key_configured: false, configured: false)
}

struct ConnectionPayload: Encodable, Sendable {
    let tunnel_id: String
    let runtime_key: String
}

struct RuntimeManifest: Decodable { let payload_id: String }

enum RuntimeInstaller {
    static func engine(resource: URL) throws -> URL {
        let fileManager = FileManager.default
        let manifest = try JSONDecoder().decode(RuntimeManifest.self, from: Data(contentsOf: resource.appendingPathComponent("runtime-manifest.json")))
        guard manifest.payload_id.range(of: "^[a-f0-9]{64}$", options: .regularExpression) != nil else {
            throw NSError(domain: "LocalFolders", code: 1, userInfo: [NSLocalizedDescriptionKey: "程序资源无效，请重新下载。"])
        }
        let support = fileManager.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent("ChatGPTLocalFolders", isDirectory: true)
        let engines = support.appendingPathComponent("Engines", isDirectory: true)
        try fileManager.createDirectory(at: support, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        try fileManager.createDirectory(at: engines, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        let engine = engines.appendingPathComponent(manifest.payload_id, isDirectory: true)
        if !fileManager.fileExists(atPath: engine.appendingPathComponent("LocalFoldersAgent").path) {
            let temporary = engines.appendingPathComponent(".install-" + UUID().uuidString, isDirectory: true)
            defer { try? fileManager.removeItem(at: temporary) }
            try fileManager.copyItem(at: resource.appendingPathComponent("Runtime"), to: temporary)
            try fileManager.setAttributes([.posixPermissions: 0o700], ofItemAtPath: temporary.path)
            if !fileManager.fileExists(atPath: engine.path) { try fileManager.moveItem(at: temporary, to: engine) }
        }
        return engine
    }
}

struct SavePayload: Encodable, Sendable {
    let revision: String
    let projects: [ProjectEntry]
}

enum Backend {
    static func run(_ action: String, input: Data? = nil) throws -> BackendReply {
        guard let resource = Bundle.main.resourceURL else {
            throw NSError(domain: "EntryManager", code: 1, userInfo: [NSLocalizedDescriptionKey: "程序资源缺失，请重新构建管理器。"])
        }
        let engine = try RuntimeInstaller.engine(resource: resource)
        let process = Process()
        process.executableURL = engine.appendingPathComponent("LocalFoldersAgent")
        process.arguments = [action]
        process.currentDirectoryURL = engine
        var environment = ProcessInfo.processInfo.environment
        for name in environment.keys where name.hasPrefix("PYTHON") || name.hasPrefix("DYLD_") || name == "OPENAI_API_KEY" || name == "CONTROL_PLANE_API_KEY" { environment.removeValue(forKey: name) }
        process.environment = environment
        let output = Pipe()
        let source = Pipe()
        process.standardOutput = output
        process.standardError = FileHandle.nullDevice
        process.standardInput = source
        try process.run()
        let deadline = DispatchWorkItem { if process.isRunning { process.terminate() } }
        DispatchQueue.global(qos: .utility).asyncAfter(deadline: .now() + 70, execute: deadline)
        defer { deadline.cancel() }
        if let input { try source.fileHandleForWriting.write(contentsOf: input) }
        try? source.fileHandleForWriting.close()
        let data = output.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        if process.terminationReason == .uncaughtSignal {
            throw NSError(domain: "EntryManager", code: 4, userInfo: [NSLocalizedDescriptionKey: "本机设置访问超时或已中断。请检查系统权限提示，然后点击刷新重试。"])
        }
        guard let reply = try? JSONDecoder().decode(BackendReply.self, from: data) else {
            throw NSError(domain: "EntryManager", code: 3, userInfo: [NSLocalizedDescriptionKey: "本地管理服务未返回有效结果。请重新打开程序；仍有问题请重新下载完整程序。"])
        }
        return reply
    }
}

@MainActor final class ManagerModel: ObservableObject {
    static let shared = ManagerModel()
    @Published var projects: [ProjectEntry] = []
    @Published var saved: [ProjectEntry] = []
    @Published var connection = ConnectionState.stopped
    @Published var busy = false
    @Published var operation = "正在打开设置…"
    @Published var error: String?
    @Published var notice = ""
    @Published var loaded = false
    @Published var manualPath = false
    @Published var folderPicker = false
    @Published var detailsExpanded = false
    @Published var setup = ChatGPTSetup.unknown
    @Published var connectionSettings = ConnectionSettings.empty
    @Published var setupSheet = false
    @Published var geminiSheet = false
    @Published var gemini = GeminiState.empty
    @Published var provider = UserDefaults.standard.string(forKey: "folder-provider") ?? "ChatGPT" {
        didSet { UserDefaults.standard.set(provider, forKey: "folder-provider"); error = nil; notice = "" }
    }
    var revision = ""
    private var connectionWarning = false
    var dirty: Bool { projects != saved }

    func perform(_ action: String, refreshOnly: Bool = false) {
        guard !busy else { return }
        if action == "start" && !connectionSettings.configured { setupSheet = true; return }
        if action == "start" && dirty {
            error = "请先保存文件夹设置，再开始连接。"
            return
        }
        var input: Data?
        if action == "apply" || action == "save-and-start" || action == "save-gemini" {
            input = try? JSONEncoder().encode(SavePayload(revision: revision, projects: projects))
        }
        busy = true
        if !refreshOnly { error = nil; notice = ""; connectionWarning = false }
        operation = ["snapshot": "正在检查…", "apply": "正在保存…", "save-and-start": "正在保存并连接…", "start": "正在连接…", "stop": "正在暂停读取…", "save-gemini": "正在保存并准备 Gemini…", "prepare-gemini": "正在准备 Gemini…", "pause-gemini": "正在暂停 Gemini 读取…"][action] ?? "正在处理…"
        let body = input
        Task {
            do {
                let reply = try await Task.detached(priority: .userInitiated) { try Backend.run(action, input: body) }.value
                if reply.ok {
                    if let state = reply.connection { connection = state }
                    if let state = reply.chatgpt_setup { setup = state }
                    if let state = reply.connection_settings { connectionSettings = state }
                    if let state = reply.gemini { gemini = state }
                    if (action == "apply" || action == "save-and-start" || action == "save-gemini" || (action == "snapshot" && !refreshOnly)),
                       let entries = reply.projects, let version = reply.revision {
                        projects = entries; saved = entries; revision = version; loaded = true
                    }
                    if action == "apply" || action == "save-and-start" || action == "save-gemini" {
                        notice = projects.isEmpty ? "列表已清空，读取已暂停。电脑里的文件没有删除。" : "文件夹设置已保存。"
                    } else if action == "stop" {
                        notice = "读取已暂停，保存的文件夹仍会保留。"
                    } else if action == "start" {
                        notice = connection.connected ? "本机连接正常。" : "已开始连接，请稍等。"
                    }
                    if action == "save-gemini" || action == "prepare-gemini" {
                        notice = projects.isEmpty ? "文件夹已清空，Gemini 读取已暂停。" : "本机已准备好，请按步骤在 Gemini 中添加。"
                        geminiSheet = !projects.isEmpty
                    } else if action == "pause-gemini" {
                        notice = "Gemini 读取已暂停；已打开的会话也会停止读取。"
                    }
                    if action == "save-and-start" && !connectionSettings.configured { setupSheet = true }
                    if let warning = reply.message, !(provider == "Gemini" && warning.hasPrefix("文件夹设置已读取，但连接状态无法确认")) {
                        error = warning; connectionWarning = true
                    } else if refreshOnly && connectionWarning && connection.known {
                        error = nil; connectionWarning = false
                    }
                } else {
                    error = reply.message ?? "操作未完成，请重试。"
                }
            } catch {
                self.error = error.localizedDescription
            }
            busy = false
        }
    }

    func configure(tunnelID: String, key: String, completion: @escaping (String?) -> Void) {
        guard !busy else { return }
        busy = true
        operation = "正在保存连接设置…"
        let payload = try? JSONEncoder().encode(ConnectionPayload(tunnel_id: tunnelID, runtime_key: key))
        Task {
            do {
                let reply = try await Task.detached(priority: .userInitiated) { try Backend.run("configure", input: payload) }.value
                if reply.ok {
                    if let settings = reply.connection_settings { connectionSettings = settings }
                    if let state = reply.connection { connection = state }
                    if let state = reply.chatgpt_setup { setup = state }
                    notice = "连接设置已保存，点击“开始连接”继续。"
                    error = nil
                    busy = false
                    completion(nil)
                } else { busy = false; completion(reply.message ?? "连接设置未保存，请重试。") }
            } catch { busy = false; completion(error.localizedDescription) }
        }
    }

    func add(_ urls: [URL]) {
        var duplicates = 0
        for url in urls {
            let canonical = url.standardizedFileURL.resolvingSymlinksInPath()
            if projects.contains(where: { $0.root == canonical.path }) { duplicates += 1; continue }
            projects.append(ProjectEntry(id: "project-" + UUID().uuidString.prefix(8).lowercased(), name: canonical.lastPathComponent, root: canonical.path, exclude: []))
        }
        error = nil
        notice = duplicates == urls.count ? "已经选过这个文件夹，不用重复添加。" : "已加入列表，保存后生效。"
    }

    func chooseFolders() {
        folderPicker = true
    }

    func canClose() -> Bool {
        if busy { NSSound.beep(); return false }
        guard dirty else { return true }
        let alert = NSAlert()
        alert.messageText = "文件夹设置还没保存"
        alert.informativeText = "现在关闭会放弃这次更改，仍使用上次保存的文件夹。"
        alert.addButton(withTitle: "继续编辑")
        alert.addButton(withTitle: "放弃更改并关闭")
        let discard = alert.runModal() == .alertSecondButtonReturn
        if discard { projects = saved }
        return discard
    }
}

struct WindowGuard: NSViewRepresentable {
    let model: ManagerModel
    final class Coordinator: NSObject, NSWindowDelegate {
        let model: ManagerModel
        init(_ model: ManagerModel) { self.model = model }
        func windowShouldClose(_ sender: NSWindow) -> Bool { model.canClose() }
    }
    func makeCoordinator() -> Coordinator { Coordinator(model) }
    func makeNSView(context: Context) -> NSView {
        let view = NSView()
        DispatchQueue.main.async { view.window?.delegate = context.coordinator }
        return view
    }
    func updateNSView(_ nsView: NSView, context: Context) {}
}

struct RemoveFolderButton: NSViewRepresentable {
    let name: String
    let action: () -> Void

    final class Coordinator: NSObject {
        var action: () -> Void
        init(_ action: @escaping () -> Void) { self.action = action }
        @objc func removeFolder(_ sender: NSButton) { action() }
    }

    func makeCoordinator() -> Coordinator { Coordinator(action) }
    func makeNSView(context: Context) -> NSButton {
        let button = NSButton(title: "移除", target: context.coordinator,
                              action: #selector(Coordinator.removeFolder(_:)))
        button.bezelStyle = .rounded
        button.setButtonType(.momentaryPushIn)
        button.toolTip = "从列表移除，电脑里的文件不会删除"
        return button
    }
    func updateNSView(_ button: NSButton, context: Context) {
        context.coordinator.action = action
        button.isEnabled = context.environment.isEnabled
        button.setAccessibilityLabel("移除文件夹：" + name)
    }
}

struct ProjectRow: View {
    let entry: ProjectEntry
    let remove: () -> Void
    var exists: Bool { FileManager.default.fileExists(atPath: entry.root) }
    var body: some View {
        HStack(spacing: 12) {
            Image(systemName: exists ? "folder" : "folder.badge.questionmark")
                .font(.system(size: 23)).foregroundStyle(exists ? Color.accentColor : Color.orange)
                .frame(width: 32).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 5) {
                Text(entry.name).font(.system(size: 14, weight: .medium)).lineLimit(1)
                Text(exists ? (entry.root as NSString).abbreviatingWithTildeInPath : "找不到这个文件夹，请重新选择")
                    .font(.system(size: 12)).foregroundStyle(.secondary)
                    .lineLimit(1).truncationMode(.middle).help(entry.root)
            }
            Spacer(minLength: 8)
            RemoveFolderButton(name: entry.name, action: remove).frame(width: 60, height: 28)
        }
        .padding(.vertical, 8)
        .accessibilityElement(children: .contain)
        .contextMenu {
            Button("在访达中查看") {
                NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: entry.root)])
            }
            Button("复制文件夹位置") {
                NSPasteboard.general.clearContents()
                NSPasteboard.general.setString(entry.root, forType: .string)
            }
        }
    }
}

@MainActor final class PathInputModel: ObservableObject {
    @Published var path = ""
    @Published var error = ""
}

struct ManualPathSheet: View {
    @ObservedObject var model: ManagerModel
    @Environment(\.dismiss) var dismiss
    @StateObject private var input = PathInputModel()
    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text("输入文件夹的位置").font(.system(size: 22, weight: .semibold))
            Text("把文件夹在电脑里的完整位置粘贴到下方。")
                .font(.system(size: 13)).foregroundStyle(.secondary)
            TextField("例如 ~/Documents/我的资料", text: $input.path)
                .textFieldStyle(.roundedBorder).onSubmit(add)
                .accessibilityLabel("文件夹位置")
            if !input.error.isEmpty { Text(input.error).foregroundStyle(.red).font(.system(size: 13)) }
            HStack {
                Spacer()
                Button("取消") { dismiss() }.keyboardShortcut(.cancelAction)
                Button("添加", action: add).buttonStyle(.borderedProminent)
                    .keyboardShortcut(.defaultAction)
                    .disabled(input.path.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            }
        }.padding(24).frame(width: 500)
    }
    func add() {
        let value = (input.path.trimmingCharacters(in: .whitespacesAndNewlines) as NSString).expandingTildeInPath
        var isDirectory: ObjCBool = false
        guard value.hasPrefix("/"), FileManager.default.fileExists(atPath: value, isDirectory: &isDirectory), isDirectory.boolValue else {
            input.error = "没有找到这个文件夹，请检查后重新粘贴。"; return
        }
        model.add([URL(fileURLWithPath: value)]); dismiss()
    }
}

@MainActor final class ConnectionInputModel: ObservableObject {
    @Published var tunnelID = ""
    @Published var runtimeKey = ""
    @Published var error = ""
}

struct ConnectionSheet: View {
    @ObservedObject var model: ManagerModel
    @Environment(\.dismiss) var dismiss
    @StateObject private var input = ConnectionInputModel()
    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text("连接你的 ChatGPT").font(.system(size: 22, weight: .semibold))
            Text("这些信息由你的 OpenAI 账户提供。程序只保存在这台 Mac，不会放入安装包或源码。")
                .font(.system(size: 13)).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            VStack(alignment: .leading, spacing: 6) {
                Text("Tunnel ID").font(.system(size: 13, weight: .medium))
                TextField("tunnel_ 开头的完整标识", text: $input.tunnelID).textFieldStyle(.roundedBorder).accessibilityLabel("Tunnel ID")
                Link("打开 OpenAI 隧道设置获取", destination: URL(string: "https://platform.openai.com/settings/organization/tunnels")!)
                    .font(.system(size: 12))
            }
            VStack(alignment: .leading, spacing: 6) {
                Text("运行密钥").font(.system(size: 13, weight: .medium))
                SecureField(model.connectionSettings.key_configured ? "已保存；不更换请留空" : "粘贴运行密钥", text: $input.runtimeKey)
                    .textFieldStyle(.roundedBorder).accessibilityLabel("运行密钥")
                Text("需要 Tunnels Read + Use 权限。更换 Tunnel ID 时，需要填写对应密钥。")
                    .font(.system(size: 12)).foregroundStyle(.secondary)
            }
            HStack(spacing: 16) {
                Link("查看官方获取与连接教程", destination: URL(string: "https://developers.openai.com/api/docs/guides/secure-mcp-tunnels")!)
                Link("打开 ChatGPT 插件页", destination: URL(string: "https://chatgpt.com/plugins")!)
            }.font(.system(size: 12))
            Text("首次设置后，还要在 ChatGPT 添加自定义 MCP 服务器，选择“隧道”，填写同一个 Tunnel ID，再安装插件。")
                .font(.system(size: 12)).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            if !input.error.isEmpty { Text(input.error).font(.system(size: 12)).foregroundStyle(.red).fixedSize(horizontal: false, vertical: true) }
            HStack {
                if model.busy { ProgressView().controlSize(.small) }
                Spacer()
                Button("取消") { input.runtimeKey = ""; dismiss() }.keyboardShortcut(.cancelAction).disabled(model.busy)
                Button("保存连接设置") {
                    input.error = ""
                    model.configure(tunnelID: input.tunnelID, key: input.runtimeKey) { message in
                        if let message { input.error = message } else { input.runtimeKey = ""; dismiss() }
                    }
                }.buttonStyle(.borderedProminent).keyboardShortcut(.defaultAction)
                    .disabled(model.busy || input.tunnelID.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            }
        }.padding(24).frame(width: 540)
            .onAppear { input.tunnelID = model.connectionSettings.tunnel_id }
            .interactiveDismissDisabled(model.busy)
    }
}

struct GeminiSheet: View {
    @ObservedObject var model: ManagerModel
    @Environment(\.dismiss) var dismiss
    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text("连接你的 Gemini 软件").font(.system(size: 22, weight: .semibold))
            Text("使用 Mac 版 Gemini 的“本地 MCP”，由 Gemini 的任务模式调用。不需要 API 密钥。")
                .font(.system(size: 13)).foregroundStyle(.secondary)
            Text("1. 在 Gemini 打开设置 → 个性化智能服务 → 关联的应用，点击“管理”，再点“自定义”。")
            Text("2. 选择“本地 MCP”，名称填“本机文件夹”，将下方内容粘贴到“命令”。")
            Text(model.gemini.command).font(.system(size: 12, design: .monospaced))
                .textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                .padding(10).frame(maxWidth: .infinity, alignment: .leading)
                .background(Color(nsColor: .textBackgroundColor), in: RoundedRectangle(cornerRadius: 6))
            HStack {
                Button("复制连接命令") {
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(model.gemini.command, forType: .string)
                    model.notice = "连接命令已复制。"
                }.disabled(!model.gemini.prepared)
                Button("打开 Gemini") {
                    if let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier: "com.google.GeminiMacOS") {
                        NSWorkspace.shared.openApplication(at: url, configuration: NSWorkspace.OpenConfiguration())
                    }
                }
            }
            Text("3. 点击 Next 完成添加。在 Gemini 输入 @ 选择“本机文件夹”；首次使用需按软件提示确认任务功能和条款。如果无法启动，请查看下方说明。")
            Button("打开 Gemini 接入说明") {
                if let url = Bundle.main.url(forResource: "Gemini 接入说明", withExtension: "md") { NSWorkspace.shared.open(url) }
            }
            Button("在访达显示连接组件") {
                NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: model.gemini.directory)])
            }.disabled(!model.gemini.prepared)
            Text("组件仅提供只读工具。Gemini 的全文件访问会扩大该进程的系统权限，需要你自行确认；程序不会自动开启。添加成功后，回到 Gemini 新对话，请它列出本机文件夹。")
                .font(.system(size: 12)).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            HStack { Spacer(); Button("完成") { dismiss() }.keyboardShortcut(.defaultAction) }
        }.font(.system(size: 13)).padding(24).frame(width: 560)
    }
}

struct ManagerView: View {
    @StateObject private var model = ManagerModel.shared
    private let timer = Timer.publish(every: 12, on: .main, in: .common).autoconnect()

    var statusTitle: String {
        if !model.loaded { return "正在打开设置…" }
        if model.provider == "Gemini" { return model.gemini.enabled ? "Gemini 本机组件已准备" : "Gemini 读取已暂停" }
        if !model.connection.known { return "暂时无法检查连接" }
        if !model.connectionSettings.configured { return "还需要设置连接" }
        if model.connection.connected { return "本机连接正常" }
        return model.connection.running ? "正在连接…" : "读取已暂停"
    }

    var primaryTitle: String {
        if !model.loaded { return "重新打开设置" }
        if model.provider == "Gemini" {
            if model.projects.isEmpty && !model.dirty { return "选择文件夹" }
            if model.dirty { return model.projects.isEmpty ? "保存更改" : "保存并准备 Gemini" }
            return model.gemini.enabled ? "查看 Gemini 接入步骤" : "启用 Gemini 读取"
        }
        if !model.connection.known { return "重新检查" }
        if model.projects.isEmpty && !model.dirty { return "选择文件夹" }
        if model.dirty { return model.projects.isEmpty ? "保存更改" : "保存并连接" }
        if model.connection.running { return model.connection.connected ? "已保存" : "正在连接…" }
        return "开始连接"
    }

    var primaryDisabled: Bool {
        model.busy || (model.provider == "ChatGPT" && model.loaded && model.connection.known && !model.dirty && model.connection.running && !model.projects.isEmpty)
    }

    var friendlyError: String {
        let text = model.error ?? ""
        if text.contains("具体项目") || text.contains("home or disk") {
            return "这个文件夹范围太大，请打开它，再选择里面的一个具体文件夹。"
        }
        if text.contains("其他程序修改") || text.contains("停止连接期间") {
            return "设置已在其他地方更新。点击“放弃更改”重新读取后再试。"
        }
        if text.contains("已保存") {
            return "文件夹已经保存，连接还没完成。请重试；仍有问题可在“更多选项”中复制详情给助手。"
        }
        if text.contains("连接状态无法确认") {
            return "文件夹设置已打开，连接状态还没检查好。点击“重新检查”重试。"
        }
        if text.contains("No such file") || text.contains("not a directory") {
            return "找不到所选的文件夹，请移除它，再重新选择。"
        }
        if text.contains("权限") || text.contains("Permission") || text.contains("Operation not permitted") {
            return "暂时无法访问文件夹。请检查电脑上的权限提示，然后重新检查。"
        }
        if text.contains("超时") || text.contains("timed out") {
            return "这次等待太久了。请检查网络和电脑上的权限提示，然后重试。"
        }
        return "这次没有完成。请重试；仍有问题可在“更多选项”中复制详情给助手。"
    }

    var nextStep: String {
        if model.provider == "Gemini" { return model.gemini.enabled ? "还需在 Gemini 软件中添加；本机准备完成不代表已连接。" : "保存文件夹后，按步骤连接 Gemini 软件。" }
        if !model.connectionSettings.configured { return "首次使用：打开“连接设置”，填写自己的连接信息。" }
        if model.setup.verified { return "回到 ChatGPT，选择“本机文件夹”后读取文件。" }
        if model.setup.known && model.setup.plugin_created { return "文件夹设置好后，还需要在 ChatGPT 中试读一次文件。" }
        return "本机准备好后，在 ChatGPT 添加“本机文件夹”插件。获取方法见连接设置。"
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            VStack(alignment: .leading, spacing: 8) {
                Text("选择 AI 可以读取的文件夹")
                    .font(.system(size: 24, weight: .semibold))
                Text("先选择，再保存。电脑里的文件不会被修改或删除。")
                    .font(.system(size: 13)).foregroundStyle(.secondary)
            }.padding(.bottom, 2)

            Picker("使用的软件", selection: $model.provider) {
                Text("ChatGPT").tag("ChatGPT")
                Text("Gemini").tag("Gemini")
            }.pickerStyle(.segmented).frame(width: 260).disabled(model.busy)

            HStack {
                Text("已选择 \(model.projects.count) 个文件夹")
                    .font(.system(size: 13, weight: .medium))
                if model.dirty { Text("未保存").font(.system(size: 12)).foregroundStyle(.orange) }
                Spacer()
                if !model.projects.isEmpty || model.dirty {
                    Button("添加文件夹") { model.chooseFolders() }.disabled(model.busy || !model.loaded)
                }
            }

            Group {
                if !model.loaded {
                    Text(model.error == nil ? "正在读取已保存的文件夹…" : "暂时没有打开设置，请点击下方按钮重试。")
                        .foregroundStyle(.secondary).font(.system(size: 13))
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else if model.projects.isEmpty {
                    ContentUnavailableView("还没有选择文件夹", systemImage: "folder.badge.plus",
                                           description: Text("只选择你愿意让 AI 读取的内容。"))
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    List(model.projects) { entry in
                        ProjectRow(entry: entry) {
                            model.projects.removeAll { $0.id == entry.id }
                            model.error = nil
                            model.notice = "已从列表移除，保存后生效。电脑里的文件不会删除。"
                        }
                    }.listStyle(.inset(alternatesRowBackgrounds: false)).scrollContentBackground(.hidden)
                }
            }
            .background(Color(nsColor: .textBackgroundColor))
            .clipShape(RoundedRectangle(cornerRadius: 8))
            .overlay(RoundedRectangle(cornerRadius: 8).stroke(Color(nsColor: .separatorColor), lineWidth: 0.5))
            .frame(minHeight: 140).disabled(model.busy)

            Text("两个软件共用这份文件夹列表。读取的内容会发送给已启用的 ChatGPT 或 Gemini。")
                .font(.system(size: 12)).foregroundStyle(.secondary)

            HStack(spacing: 12) {
                if model.dirty {
                    Button("放弃更改") { model.perform("snapshot") }.disabled(model.busy)
                }
                Spacer()
                Button(primaryTitle, action: primaryAction)
                    .buttonStyle(.borderedProminent).controlSize(.large)
                    .keyboardShortcut("s", modifiers: .command)
                    .disabled(primaryDisabled)
            }

            Divider()

            HStack(spacing: 12) {
                Label(statusTitle, systemImage: model.provider == "ChatGPT" && model.connection.connected ? "checkmark.circle.fill" : "circle")
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(model.provider == "ChatGPT" && model.connection.connected ? Color.green : Color.primary)
                Spacer()
                if model.provider == "Gemini" ? model.gemini.enabled : model.connection.running {
                    Button("暂停读取") { model.perform(model.provider == "Gemini" ? "pause-gemini" : "stop") }.disabled(model.busy)
                }
            }
            if model.provider == "ChatGPT" && model.connection.running && !model.connection.connected {
                Text("请保持电脑联网，程序会自动重试。")
                    .font(.system(size: 12)).foregroundStyle(.secondary)
            }
            HStack(alignment: .firstTextBaseline) {
                Text(nextStep).font(.system(size: 12)).foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer()
                if model.provider == "ChatGPT" {
                    Button("连接设置…") { model.setupSheet = true }.disabled(model.busy)
                }
            }
            DisclosureGroup("更多选项", isExpanded: $model.detailsExpanded) {
                VStack(alignment: .leading, spacing: 12) {
                    HStack(spacing: 12) {
                        Button("输入文件夹位置…") { model.manualPath = true }
                        Button("重新检查") { model.perform("snapshot", refreshOnly: model.loaded) }
                    }.disabled(model.busy || !model.loaded)
                    if model.provider == "ChatGPT" { HStack(spacing: 16) {
                        checkpoint("程序运行", ok: model.connection.live)
                        checkpoint("准备完成", ok: model.connection.ready)
                        checkpoint("服务通信", ok: model.connection.polling)
                    } }
                    Text("关闭窗口后连接仍会保留。需要停用时，点击“暂停读取”。")
                        .font(.system(size: 12)).foregroundStyle(.secondary)
                    if let details = model.error {
                        Text(details).font(.system(size: 12)).foregroundStyle(.secondary)
                            .lineLimit(4).textSelection(.enabled).help(details)
                        Button("复制详细信息") {
                            NSPasteboard.general.clearContents()
                            NSPasteboard.general.setString(details, forType: .string)
                        }
                    }
                }.padding(.top, 12)
            }
            .font(.system(size: 12))

            Group {
                if model.busy {
                    HStack(spacing: 8) { ProgressView().controlSize(.small); Text(model.operation) }
                } else if model.error != nil {
                    Label(friendlyError, systemImage: "exclamationmark.triangle.fill")
                        .foregroundStyle(.red).fixedSize(horizontal: false, vertical: true)
                } else {
                    Text(model.notice).foregroundStyle(.secondary)
                }
            }.font(.system(size: 12)).frame(minHeight: 18, alignment: .leading)
        }
        .padding(24).frame(minWidth: 660, minHeight: 540)
        .background(Color(nsColor: .windowBackgroundColor))
        .background(WindowGuard(model: model).frame(width: 0, height: 0))
        .sheet(isPresented: $model.setupSheet) { ConnectionSheet(model: model) }
        .sheet(isPresented: $model.geminiSheet) { GeminiSheet(model: model) }
        .sheet(isPresented: $model.manualPath) { ManualPathSheet(model: model) }
        .fileImporter(isPresented: $model.folderPicker, allowedContentTypes: [.folder], allowsMultipleSelection: true) { result in
            switch result {
            case .success(let urls):
                let access = urls.filter { $0.startAccessingSecurityScopedResource() }
                defer { access.forEach { $0.stopAccessingSecurityScopedResource() } }
                model.add(urls)
            case .failure(let error):
                if (error as NSError).code != NSUserCancelledError { model.error = error.localizedDescription }
            }
        }
        .onAppear { model.perform("snapshot") }
        .onReceive(timer) { _ in if model.loaded { model.perform("snapshot", refreshOnly: true) } }
    }

    func primaryAction() {
        if !model.loaded { model.perform("snapshot"); return }
        if model.provider == "Gemini" {
            if model.projects.isEmpty && !model.dirty { model.chooseFolders() }
            else if model.dirty { model.perform("save-gemini") }
            else if model.gemini.enabled { model.geminiSheet = true }
            else { model.perform("prepare-gemini") }
            return
        }
        if !model.connection.known { model.perform("snapshot", refreshOnly: true); return }
        if model.projects.isEmpty && !model.dirty { model.chooseFolders(); return }
        if model.dirty {
            model.perform(model.projects.isEmpty ? "apply" : "save-and-start")
        } else {
            model.perform("start")
        }
    }

    func checkpoint(_ label: String, ok: Bool) -> some View {
        Label(label, systemImage: ok ? "checkmark.circle.fill" : "circle")
            .font(.system(size: 12)).foregroundStyle(.secondary)
            .accessibilityLabel(label + (ok ? "已完成" : "尚未完成"))
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApplication.shared.setActivationPolicy(.regular)
        NSApplication.shared.activate(ignoringOtherApps: true)
        NSApplication.shared.applicationIconImage = NSImage(systemSymbolName: "folder.badge.gearshape", accessibilityDescription: "ChatGPT 文件夹设置")
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        ManagerModel.shared.canClose() ? .terminateNow : .terminateCancel
    }
}

@main struct ProjectEntryManagerApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) var delegate
    var body: some Scene {
        WindowGroup("ChatGPT 文件夹设置") { ManagerView() }
            .defaultSize(width: 740, height: 620)
            .windowResizability(.contentMinSize)
            .commands {
                CommandGroup(replacing: .newItem) {}
                CommandGroup(replacing: .appSettings) {}
            }
    }
}
