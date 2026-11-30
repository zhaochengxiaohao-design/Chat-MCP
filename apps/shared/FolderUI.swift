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

struct BackendReply: Decodable, Sendable {
    let ok: Bool
    let projects: [ProjectEntry]?
    let revision: String?
    let message: String?
}
struct BackendResult: Sendable { let reply: BackendReply; let data: Data }

struct RuntimeManifest: Decodable { let payload_id: String }

enum RuntimeInstaller {
    static func engine(resource: URL) throws -> URL {
        let fileManager = FileManager.default
        let manifest = try JSONDecoder().decode(RuntimeManifest.self, from: Data(contentsOf: resource.appendingPathComponent("runtime-manifest.json")))
        guard manifest.payload_id.range(of: "^[a-f0-9]{64}$", options: .regularExpression) != nil else {
            throw NSError(domain: "LocalFolders", code: 1, userInfo: [NSLocalizedDescriptionKey: "程序资源无效，请重新下载。"])
        }
        let support = fileManager.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent(AppIdentity.supportDirectory, isDirectory: true)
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
    static func run(_ action: String, input: Data? = nil) throws -> BackendResult {
        guard let resource = Bundle.main.resourceURL else {
            throw NSError(domain: "EntryManager", code: 1, userInfo: [NSLocalizedDescriptionKey: "程序资源缺失，请重新构建管理器。"])
        }
        let engine = try RuntimeInstaller.engine(resource: resource)
        let process = Process()
        process.executableURL = engine.appendingPathComponent("LocalFoldersAgent")
        process.arguments = [action]
        process.currentDirectoryURL = engine
        var environment = ProcessInfo.processInfo.environment
        for name in environment.keys where name.hasPrefix("PYTHON") || name.hasPrefix("DYLD_") || name.hasSuffix("_API_KEY") { environment.removeValue(forKey: name) }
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
        return BackendResult(reply: reply, data: data)
    }
}

@MainActor class FolderModel: ObservableObject {
    @Published var projects: [ProjectEntry] = []
    @Published var saved: [ProjectEntry] = []
    @Published var busy = false
    @Published var operation = "正在打开设置…"
    @Published var error: String?
    @Published var notice = ""
    @Published var loaded = false
    @Published var manualPath = false
    @Published var folderPicker = false
    @Published var detailsExpanded = false
    var revision = ""
    var dirty: Bool { projects != saved }
    var running: Bool { false }
    var disableWhileRunning: Bool { true }
    var runningActionTitle: String { "已保存" }
    var startTitle: String { "启用读取" }
    var windowTitle: String { "选择 \(AppIdentity.provider) 可以读取的文件夹" }
    var windowHint: String { "先选择，再保存。电脑里的文件不会被修改或删除。" }
    var pauseTitle: String { "暂停读取" }
    var accessName: String { "读取" }

    func updateState(_ data: Data) {}
    func completed(_ action: String) {}
    func activate() {}

    var primaryTitle: String {
        if !loaded { return "重新打开设置" }
        if projects.isEmpty && !dirty { return "选择文件夹" }
        if dirty { return projects.isEmpty ? "保存更改" : "保存并启用" }
        return running ? runningActionTitle : startTitle
    }

    func primaryAction() {
        if !loaded { perform("snapshot"); return }
        if projects.isEmpty && !dirty { chooseFolders(); return }
        if dirty { perform(projects.isEmpty ? "apply" : "save-and-start"); return }
        if running { activate() } else { perform("start") }
    }

    func perform(_ action: String, refreshOnly: Bool = false) {
        guard !busy else { return }
        if action == "start" && dirty { error = "请先保存文件夹设置，再启用读取。"; return }
        let saving = action == "apply" || action == "save-and-start"
        let input = saving ? try? JSONEncoder().encode(SavePayload(revision: revision, projects: projects)) : nil
        busy = true
        if !refreshOnly { error = nil; notice = "" }
        operation = ["snapshot": "正在检查…", "apply": "正在保存…", "save-and-start": "正在保存并启用…",
                     "start": "正在启用\(accessName)…", "stop": "正在暂停\(accessName)…"][action] ?? "正在处理…"
        Task {
            do {
                let result = try await Task.detached(priority: .userInitiated) { try Backend.run(action, input: input) }.value
                let reply = result.reply
                if reply.ok {
                    updateState(result.data)
                    if (saving || (action == "snapshot" && (!refreshOnly || !dirty))),
                       let entries = reply.projects, let version = reply.revision {
                        projects = entries; saved = entries; revision = version; loaded = true
                    }
                    if saving { notice = projects.isEmpty ? "列表已清空，\(accessName)已暂停。电脑里的文件没有删除。" : "文件夹设置已保存。" }
                    else if action == "stop" { notice = "\(accessName)已暂停，保存的文件夹仍会保留。" }
                    else if action == "start" { notice = "本机\(accessName)已启用。" }
                    if let message = reply.message { error = message }
                    else if refreshOnly { error = nil }
                    completed(action)
                } else { error = reply.message ?? "操作未完成，请重试。" }
            } catch { self.error = error.localizedDescription }
            busy = false
        }
    }

    func add(_ urls: [URL]) {
        var duplicates = 0
        for url in urls {
            let canonical = url.standardizedFileURL.resolvingSymlinksInPath()
            if projects.contains(where: { $0.root == canonical.path }) { duplicates += 1; continue }
            projects.append(ProjectEntry(id: "project-" + UUID().uuidString.prefix(8).lowercased(),
                                         name: canonical.lastPathComponent, root: canonical.path, exclude: []))
        }
        error = nil
        notice = duplicates == urls.count ? "已经选过这个文件夹，不用重复添加。" : "已加入列表，保存后生效。"
    }

    func chooseFolders() { folderPicker = true }

    func canClose() -> Bool {
        if busy { NSSound.beep(); return false }
        guard dirty else { return true }
        let alert = NSAlert()
        alert.messageText = "文件夹设置还没保存"
        alert.informativeText = "现在关闭会放弃这次更改，仍使用上次保存的文件夹。"
        alert.addButton(withTitle: "继续编辑"); alert.addButton(withTitle: "放弃更改并关闭")
        let discard = alert.runModal() == .alertSecondButtonReturn
        if discard { projects = saved }
        return discard
    }

    var friendlyError: String {
        let text = error ?? ""
        if text.contains("具体文件夹") || text.contains("home or disk") { return "这个文件夹范围太大，请选择里面的一个具体文件夹。" }
        if text.contains("其他程序修改") { return "设置已在其他地方更新。点击“放弃更改”重新读取后再试。" }
        if text.contains("已保存") { return "文件夹已经保存，读取尚未启用。请重试，或在“更多选项”中查看原因。" }
        if text.contains("No such file") || text.contains("not a directory") { return "找不到所选文件夹，请移除后重新选择。" }
        if text.contains("权限") || text.contains("Permission") || text.contains("Operation not permitted") { return "暂时无法访问文件夹。请检查电脑上的权限提示，然后重新检查。" }
        if text.contains("超时") || text.contains("timed out") { return "这次等待太久了。请检查网络和电脑上的权限提示，然后重试。" }
        return "这次没有完成。请重试，或在“更多选项”中复制详情给助手。"
    }
}


struct WindowGuard: NSViewRepresentable {
    let model: FolderModel
    final class Coordinator: NSObject, NSWindowDelegate {
        let model: FolderModel
        init(_ model: FolderModel) { self.model = model }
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

struct ProjectRow<Accessory: View>: View {
    let entry: ProjectEntry
    let accessory: Accessory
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
            accessory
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
    @ObservedObject var model: FolderModel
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

struct FolderScreen<Status: View, Diagnostics: View, Accessory: View>: View {
    @ObservedObject var model: FolderModel
    let status: () -> Status
    let diagnostics: () -> Diagnostics
    let accessory: (ProjectEntry) -> Accessory
    private let timer = Timer.publish(every: 12, on: .main, in: .common).autoconnect()

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            VStack(alignment: .leading, spacing: 8) {
                Text(model.windowTitle).font(.system(size: 24, weight: .semibold))
                Text(model.windowHint).font(.system(size: 13)).foregroundStyle(.secondary)
            }.padding(.bottom, 2)
            HStack {
                Text("已选择 \(model.projects.count) 个文件夹").font(.system(size: 13, weight: .medium))
                if model.dirty { Text("未保存").font(.system(size: 12)).foregroundStyle(.orange) }
                Spacer()
                if !model.projects.isEmpty || model.dirty {
                    Button("添加文件夹") { model.chooseFolders() }.disabled(model.busy || !model.loaded)
                }
            }
            Group {
                if !model.loaded {
                    Text(model.error == nil ? "正在读取已保存的文件夹…" : "暂时没有打开设置，请点击下方按钮重试。")
                        .foregroundStyle(.secondary).font(.system(size: 13)).frame(maxWidth: .infinity, maxHeight: .infinity)
                } else if model.projects.isEmpty {
                    ContentUnavailableView("还没有选择文件夹", systemImage: "folder.badge.plus",
                                           description: Text("只选择你愿意让 \(AppIdentity.provider) 读取的内容。"))
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    List(model.projects) { entry in
                        ProjectRow(entry: entry, accessory: accessory(entry)) {
                            model.projects.removeAll { $0.id == entry.id }
                            model.error = nil; model.notice = "已从列表移除，保存后生效。电脑里的文件不会删除。"
                        }
                    }.listStyle(.inset(alternatesRowBackgrounds: false)).scrollContentBackground(.hidden)
                }
            }
            .background(Color(nsColor: .textBackgroundColor))
            .clipShape(RoundedRectangle(cornerRadius: 8))
            .overlay(RoundedRectangle(cornerRadius: 8).stroke(Color(nsColor: .separatorColor), lineWidth: 0.5))
            .frame(minHeight: 140).disabled(model.busy)
            Text("所选文件夹的内容，读取时会发送给 \(AppIdentity.provider)。这份列表只在本程序中生效。")
                .font(.system(size: 12)).foregroundStyle(.secondary)
            HStack(spacing: 12) {
                if model.dirty { Button("放弃更改") { model.perform("snapshot") }.disabled(model.busy) }
                Spacer()
                Button(model.primaryTitle) { model.primaryAction() }
                    .buttonStyle(.borderedProminent).controlSize(.large).keyboardShortcut("s", modifiers: .command)
                    .disabled(model.busy || (model.loaded && !model.dirty && model.running && model.disableWhileRunning && !model.projects.isEmpty))
            }
            Divider()
            status()
            DisclosureGroup("更多选项", isExpanded: $model.detailsExpanded) {
                VStack(alignment: .leading, spacing: 12) {
                    HStack(spacing: 12) {
                        Button("输入文件夹位置…") { model.manualPath = true }
                        Button("重新检查") { model.perform("snapshot", refreshOnly: model.loaded) }
                    }.disabled(model.busy || !model.loaded)
                    diagnostics()
                    Text("关闭窗口不会暂停\(model.accessName)。需要停用时，点击“\(model.pauseTitle)”。").font(.system(size: 12)).foregroundStyle(.secondary)
                    if let details = model.error {
                        Text(details).font(.system(size: 12)).foregroundStyle(.secondary).lineLimit(4).textSelection(.enabled).help(details)
                        Button("复制详细信息") {
                            NSPasteboard.general.clearContents(); NSPasteboard.general.setString(details, forType: .string)
                        }
                    }
                }.padding(.top, 12)
            }.font(.system(size: 12))
            Group {
                if model.busy { HStack(spacing: 8) { ProgressView().controlSize(.small); Text(model.operation) } }
                else if model.error != nil { Label(model.friendlyError, systemImage: "exclamationmark.triangle.fill").foregroundStyle(.red).fixedSize(horizontal: false, vertical: true) }
                else { Text(model.notice).foregroundStyle(.secondary) }
            }.font(.system(size: 12)).frame(minHeight: 18, alignment: .leading)
        }
        .padding(24).frame(minWidth: 660, minHeight: 540).background(Color(nsColor: .windowBackgroundColor))
        .background(WindowGuard(model: model).frame(width: 0, height: 0))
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
        .onAppear { AppDelegate.currentModel = model; model.perform("snapshot") }
        .onReceive(timer) { _ in if model.loaded { model.perform("snapshot", refreshOnly: true) } }
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    @MainActor static weak var currentModel: FolderModel?
    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApplication.shared.setActivationPolicy(.regular)
        NSApplication.shared.activate(ignoringOtherApps: true)
        if Bundle.main.object(forInfoDictionaryKey: "CFBundleIconFile") == nil {
            NSApplication.shared.applicationIconImage = NSImage(systemSymbolName: "folder.badge.gearshape", accessibilityDescription: AppIdentity.name)
        }
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        Self.currentModel?.canClose() == false ? .terminateCancel : .terminateNow
    }
}
