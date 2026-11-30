import SwiftUI
import AppKit

enum AppIdentity {
    static let name = "Gemini 文件夹设置"
    static let provider = "Gemini"
    static let supportDirectory = "GeminiLocalFolders"
}

struct GeminiState: Decodable {
    var prepared: Bool
    var enabled: Bool
    var directory: String
    var command: String
    var project_count: Int
    static let empty = GeminiState(prepared: false, enabled: false, directory: "", command: "", project_count: 0)
}
struct GeminiSnapshot: Decodable { let gemini: GeminiState? }

@MainActor final class GeminiModel: FolderModel {
    @Published var gemini = GeminiState.empty
    @Published var setupSheet = false
    private var wasPrepared = false
    override var running: Bool { gemini.enabled }
    override var disableWhileRunning: Bool { false }
    override var runningActionTitle: String { "打开 Gemini" }
    override func updateState(_ data: Data) {
        guard let value = try? JSONDecoder().decode(GeminiSnapshot.self, from: data).gemini else { return }
        wasPrepared = gemini.prepared; gemini = value
    }
    override func completed(_ action: String) {
        if action == "start" || action == "save-and-start" {
            if gemini.enabled {
                notice = "本机读取已启用。在 Gemini 输入 @，选择“本机文件夹”使用。"
                if !wasPrepared { setupSheet = true }
            }
        }
    }
    override func activate() {
        guard let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier: "com.google.GeminiMacOS") else {
            error = "没有找到 Gemini 软件，请先安装 Mac 版 Gemini。"; return
        }
        NSWorkspace.shared.openApplication(at: url, configuration: NSWorkspace.OpenConfiguration())
    }
}

struct GeminiStatus: View {
    @ObservedObject var model: GeminiModel
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Label(model.running ? "本机读取已启用" : "读取已暂停", systemImage: "circle")
                    .font(.system(size: 13, weight: .medium))
                Spacer()
                if model.running { Button("暂停读取") { model.perform("stop") }.disabled(model.busy) }
            }
            HStack(alignment: .firstTextBaseline) {
                Text("在 Gemini 输入 @，选择“本机文件夹”。首次添加见接入设置。")
                    .font(.system(size: 12)).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                Spacer()
                Button("接入设置…") { model.setupSheet = true }.disabled(model.busy || !model.gemini.prepared)
            }
        }
    }
}

struct GeminiConnectionSheet: View {
    @ObservedObject var model: GeminiModel
    @Environment(\.dismiss) var dismiss
    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text("连接你的 Gemini 软件").font(.system(size: 22, weight: .semibold))
            Text("通过 Gemini 的本地 MCP 和任务模式使用，不需要 API 密钥。").foregroundStyle(.secondary)
            Text("1. Gemini 设置 → 个性化智能服务 → 关联的应用 → 管理 → 自定义 → 本地 MCP。")
            Text("2. 名称填“本机文件夹”，把下方内容粘贴到“命令”。")
            Text(model.gemini.command).font(.system(size: 12, design: .monospaced)).textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true).padding(10).frame(maxWidth: .infinity, alignment: .leading)
                .background(Color(nsColor: .textBackgroundColor), in: RoundedRectangle(cornerRadius: 6))
            HStack {
                Button("复制连接命令") {
                    NSPasteboard.general.clearContents(); NSPasteboard.general.setString(model.gemini.command, forType: .string)
                }
                Button("打开 Gemini") { model.activate() }
            }
            Text("3. 完成添加后，在 Gemini 输入 @ 选择“本机文件夹”。首次需按软件提示确认任务功能及条款。")
            Button("打开接入说明") {
                if let url = Bundle.main.url(forResource: "使用说明", withExtension: "md") { NSWorkspace.shared.open(url) }
            }
            Text("默认先关闭全文件访问；如果启动失败，请查看接入说明。全文件访问会扩大该进程的系统权限，需你自行确认。本程序始终只提供按所选目录查询的只读工具。")
                .font(.system(size: 12)).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            HStack { Spacer(); Button("完成") { dismiss() }.keyboardShortcut(.defaultAction) }
        }.font(.system(size: 13)).padding(24).frame(width: 560)
    }
}

struct GeminiView: View {
    @StateObject private var model = GeminiModel()
    var body: some View {
        FolderScreen(model: model, status: { GeminiStatus(model: model) }, diagnostics: { EmptyView() }, accessory: { _ in EmptyView() })
            .sheet(isPresented: $model.setupSheet) { GeminiConnectionSheet(model: model) }
    }
}

@main struct GeminiFoldersApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) var delegate
    var body: some Scene {
        WindowGroup(AppIdentity.name) { GeminiView() }.defaultSize(width: 740, height: 620).windowResizability(.contentMinSize)
            .commands { CommandGroup(replacing: .newItem) {}; CommandGroup(replacing: .appSettings) {} }
    }
}
