import SwiftUI
import AppKit

enum AppIdentity {
    static let name = "ChatGPT 文件夹设置"
    static let provider = "ChatGPT"
    static let supportDirectory = "ChatGPTLocalFolders"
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

struct ChatGPTSnapshot: Decodable {
    let connection: ConnectionState?
    let connection_settings: ConnectionSettings?
    let chatgpt_setup: ChatGPTSetup?
    let edits: EditState?
}

@MainActor final class ChatGPTModel: FolderModel {
    @Published var connection = ConnectionState.stopped
    @Published var connectionSettings = ConnectionSettings.empty
    @Published var setup = ChatGPTSetup.unknown
    @Published var setupSheet = false
    @Published var editState = EditState.empty
    @Published var reviewSheet = false
    @Published var preview: EditPreview?
    @Published var reviewMessage = ""
    @Published var editingAccess = false
    override var windowTitle: String { "选择 ChatGPT 可以访问的文件夹" }
    override var windowHint: String { "保存文件夹后，可以在 Chat 中读取文件或提出修改。" }
    override var pauseTitle: String { "暂停访问" }
    override var accessName: String { "访问" }
    var needsEditStart: Bool { running && (editState.needs_restart == true || !editState.active) }
    override var disableWhileRunning: Bool { !needsEditStart }
    override var runningActionTitle: String { needsEditStart ? "启用文件修改" : "已保存" }
    override func activate() { if needsEditStart { perform("start") } }
    override var running: Bool { connection.running }
    override var startTitle: String { "开始连接" }
    override var primaryTitle: String {
        if loaded && !connection.known { return "重新检查" }
        return super.primaryTitle
    }
    override func primaryAction() {
        if loaded && !connection.known { perform("snapshot", refreshOnly: true); return }
        if loaded && !dirty && !projects.isEmpty && !connectionSettings.configured { setupSheet = true; return }
        super.primaryAction()
    }
    override func updateState(_ data: Data) {
        guard let state = try? JSONDecoder().decode(ChatGPTSnapshot.self, from: data) else { return }
        if let value = state.connection {
            connection = value
            if value.connected && notice == "已开始连接，请稍等。" { notice = "" }
        }
        if let value = state.connection_settings { connectionSettings = value }
        if let value = state.chatgpt_setup { setup = value }
        if let value = state.edits { editState = value }
    }
    override func completed(_ action: String) {
        if action == "save-and-start" && !projects.isEmpty && !connectionSettings.configured { setupSheet = true }
        if action == "start" { notice = connection.connected ? "本机连接正常。" : "已开始连接，请稍等。" }
    }
    func configure(tunnelID: String, key: String, completion: @escaping (String?) -> Void) {
        guard !busy else { return }
        busy = true; operation = "正在保存连接设置…"
        let input = try? JSONEncoder().encode(ConnectionPayload(tunnel_id: tunnelID, runtime_key: key))
        Task {
            do {
                let result = try await Task.detached(priority: .userInitiated) { try Backend.run("configure", input: input) }.value
                if result.reply.ok {
                    updateState(result.data); notice = "连接设置已保存，点击“开始连接”继续。"; error = nil
                    busy = false; completion(nil)
                } else { busy = false; completion(result.reply.message ?? "连接设置未保存，请重试。") }
            } catch { busy = false; completion(error.localizedDescription) }
        }
    }
}

struct ChatGPTStatus: View {
    @ObservedObject var model: ChatGPTModel
    var title: String {
        if !model.connectionSettings.configured { return "还需要设置连接" }
        if !model.connection.known { return "暂时无法检查连接" }
        if model.connection.connected { return "本机连接正常" }
        return model.connection.running ? "正在连接…" : "访问已暂停"
    }
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            EditRequestsButton(model: model)
            Divider()
            HStack {
                Label(title, systemImage: model.connection.connected ? "checkmark.circle.fill" : "circle")
                    .font(.system(size: 13, weight: .medium)).foregroundStyle(model.connection.connected ? Color.green : Color.primary)
                Spacer()
                if model.running { Button(model.pauseTitle) { model.perform("stop") }.disabled(model.busy) }
            }
            HStack(alignment: .firstTextBaseline) {
                Text(model.setup.verified ? "在 ChatGPT 输入 @，选择“本机文件夹”使用。" : "首次使用需在 ChatGPT 添加自己的“本机文件夹”插件。")
                    .font(.system(size: 12)).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                Spacer()
                Button("连接设置…") { model.setupSheet = true }.disabled(model.busy)
            }
        }
    }
}

struct ChatGPTView: View {
    @StateObject private var model = ChatGPTModel()
    var body: some View {
        FolderScreen(model: model, status: { ChatGPTStatus(model: model) }, diagnostics: {
            HStack(spacing: 16) {
                checkpoint("程序运行", ok: model.connection.live)
                checkpoint("准备完成", ok: model.connection.ready)
                checkpoint("服务通信", ok: model.connection.polling)
            }
        }, accessory: { FolderEditMode(model: model, entry: $0) })
            .sheet(isPresented: $model.setupSheet) { ConnectionSheet(model: model) }
            .sheet(isPresented: $model.reviewSheet) { EditReviewSheet(model: model) }
    }
    func checkpoint(_ title: String, ok: Bool) -> some View {
        Label(title, systemImage: ok ? "checkmark.circle.fill" : "circle").font(.system(size: 12)).foregroundStyle(.secondary)
    }
}

@main struct ChatGPTFoldersApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) var delegate
    var body: some Scene {
        WindowGroup(AppIdentity.name) { ChatGPTView() }.defaultSize(width: 740, height: 710).windowResizability(.contentMinSize)
            .commands { CommandGroup(replacing: .newItem) {}; CommandGroup(replacing: .appSettings) {} }
    }
}


@MainActor final class ConnectionInputModel: ObservableObject {
    @Published var tunnelID = ""
    @Published var runtimeKey = ""
    @Published var error = ""
}

struct ConnectionSheet: View {
    @ObservedObject var model: ChatGPTModel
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
