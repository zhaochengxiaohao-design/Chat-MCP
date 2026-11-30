import AppKit
import SwiftUI

enum EditMode: String, Codable, CaseIterable, Identifiable {
    case ask, auto, full
    var id: Self { self }
    var title: String {
        switch self {
        case .ask: return "请求批准"
        case .auto: return "帮我批准"
        case .full: return "完全访问"
        }
    }
    var hint: String {
        switch self {
        case .ask: return "每次写入前，在这台 Mac 查看改动并决定是否保存。"
        case .auto: return "普通文档的小改动自动保存。代码、删除和较大改动由你批准。"
        case .full: return "ChatGPT 可在所选文件夹直接新建、修改和删除支持的文本文件。"
        }
    }
}

struct EditRequest: Decodable, Identifiable {
    let id: String
    let folder: String
    let path: String
    let action: String
}

struct EditState: Decodable {
    let mode: EditMode
    let active: Bool
    let pending: [EditRequest]
    var writable_count: Int?
    var needs_restart: Bool?
    static let empty = EditState(mode: .ask, active: false, pending: [])
}

struct EditPreview: Decodable {
    let request_id: String
    let status: String
    let message: String
    let folder: String?
    let path: String?
    let action: String?
    let line: Int?
    let before: String?
    let after: String?
    let review_token: String?
}

private struct EditReply: Decodable {
    let edits: EditState
    let review: EditPreview?
}

private func actionTitle(_ action: String?) -> String {
    switch action {
    case "create": return "新建文件"
    case "delete": return "删除文件"
    default: return "修改文件"
    }
}

extension ChatGPTModel {
    func editAction(_ action: String, fields: [String: String] = [:]) {
        guard !requestsBusy else { return }
        busy = true
        editingAccess = true
        operation = "正在处理修改请求…"
        reviewMessage = ""
        let input = try? JSONEncoder().encode(fields)
        Task {
            defer { editingAccess = false; busy = false }
            do {
                let result = try await Task.detached(priority: .userInitiated) { try Backend.run(action, input: input) }.value
                guard result.reply.ok else {
                    reviewMessage = result.reply.message ?? "未能读取修改请求，请重试。"
                    return
                }
                let reply = try JSONDecoder().decode(EditReply.self, from: result.data)
                var state = reply.edits
                state.needs_restart = editState.needs_restart
                let hadPending = !editState.pending.isEmpty
                editState = state
                if let review = reply.review {
                    preview = review.status == "pending" ? review : nil
                    if preview == nil { reviewMessage = review.message }
                } else if action == "edit-mode" {
                    notice = "已切换到“\(state.mode.title)”。" + (hadPending ? "原先待批准的请求已取消。" : "")
                    preview = nil
                }
            } catch {
                reviewMessage = error.localizedDescription
            }
        }
    }

    func chooseMode(_ mode: EditMode) {
        guard mode != editState.mode, !requestsBusy else { return }
        if mode == .full {
            let alert = NSAlert()
            alert.messageText = "允许直接修改所选文件夹？"
            alert.informativeText = "ChatGPT 将能直接新建、改写和删除其中支持的文本文件，每次操作前都不会再向这台 Mac 请求批准。你可以随时切回“请求批准”。"
            alert.addButton(withTitle: "取消")
            alert.addButton(withTitle: "启用完全访问")
            guard alert.runModal() == .alertSecondButtonReturn else { return }
        }
        editAction("edit-mode", fields: ["mode": mode.rawValue, "previous": editState.mode.rawValue])
    }

    func decide(_ decision: String, for review: EditPreview) {
        guard let token = review.review_token else { return }
        editAction("edit-review", fields: ["request_id": review.request_id, "decision": decision, "review_token": token])
    }
}

struct EditControls: View {
    @ObservedObject var model: ChatGPTModel

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 12) {
                Text("修改文件时").font(.system(size: 13, weight: .medium))
                Picker("修改批准方式", selection: Binding(get: { model.editState.mode }, set: model.chooseMode)) {
                    ForEach(EditMode.allCases) { mode in Text(mode.title).tag(mode) }
                }
                .pickerStyle(.segmented).labelsHidden().frame(maxWidth: 300)
                .disabled(model.requestsBusy || !model.loaded)
                Spacer(minLength: 4)
                Button(model.editState.pending.isEmpty ? "查看修改请求…" : "查看 \(model.editState.pending.count) 条待批准修改…") {
                    model.preview = nil
                    model.reviewMessage = ""
                    model.reviewSheet = true
                }.disabled(model.requestsBusy || !model.loaded)
            }
            Text(model.editState.mode.hint).font(.system(size: 12)).foregroundStyle(.secondary)
            if model.editState.active && model.editState.writable_count == 0 {
                Text("当前文件夹受保护，仅可读取。需要修改时，请选择具体的资料文件夹。")
                    .font(.system(size: 12)).foregroundStyle(.secondary)
            }
            if !model.reviewSheet && !model.reviewMessage.isEmpty {
                Text(model.reviewMessage).font(.system(size: 12)).foregroundStyle(.secondary)
            }
        }
    }
}

struct EditReviewSheet: View {
    @ObservedObject var model: ChatGPTModel
    @Environment(\.dismiss) var dismiss

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(model.preview == nil ? "待批准的修改" : actionTitle(model.preview?.action))
                .font(.system(size: 22, weight: .semibold))
            if let review = model.preview {
                Text(verbatim: [review.folder, review.path].compactMap { $0 }.joined(separator: "/"))
                    .textSelection(.enabled).font(.callout).foregroundStyle(.secondary)
                if review.action == "replace", let line = review.line {
                    Text("从第 \(line) 行开始替换").font(.callout)
                }
                ScrollView {
                    VStack(alignment: .leading, spacing: 16) {
                        if review.action != "create" { fragment("将移除的内容", review.before ?? "") }
                        if review.action != "delete" { fragment("将写入的内容", review.after ?? "") }
                    }.frame(maxWidth: .infinity, alignment: .leading).padding(12)
                }.background(Color(nsColor: .textBackgroundColor), in: RoundedRectangle(cornerRadius: 8))
                HStack {
                    Button("返回列表") { model.preview = nil; model.editAction("edit-list") }
                    Spacer()
                    Button("拒绝") { model.decide("reject", for: review) }
                    Button(review.action == "delete" ? "批准并删除" : "批准并保存") { model.decide("approve", for: review) }
                        .buttonStyle(.borderedProminent)
                }
            } else {
                if model.editState.pending.isEmpty {
                    ContentUnavailableView("没有待批准的修改", systemImage: "tray",
                                           description: Text("Chat 发来需要你决定的修改时，会列在这里。"))
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    ScrollView {
                        VStack(alignment: .leading, spacing: 10) {
                            ForEach(model.editState.pending) { request in
                                requestRow(request)
                                Divider()
                            }
                        }.padding(12)
                    }.frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                        .background(Color(nsColor: .textBackgroundColor), in: RoundedRectangle(cornerRadius: 8))
                }
                HStack {
                    Button("刷新") { model.editAction("edit-list") }
                    Spacer()
                    Button("关闭") { dismiss() }.keyboardShortcut(.cancelAction)
                }
            }
            if !model.reviewMessage.isEmpty { Text(model.reviewMessage).font(.callout).textSelection(.enabled) }
            if model.editingAccess { ProgressView().controlSize(.small).accessibilityLabel("正在处理") }
        }
        .padding(24).frame(width: 600, height: 460)
        .disabled(model.editingAccess).interactiveDismissDisabled(model.editingAccess)
        .onAppear { model.editAction("edit-list") }
    }

    private func requestRow(_ request: EditRequest) -> some View {
        HStack {
            VStack(alignment: .leading, spacing: 4) {
                Text(verbatim: request.path).fontWeight(.medium)
                Text(verbatim: actionTitle(request.action) + " · " + request.folder)
                    .font(.caption).foregroundStyle(.secondary)
            }
            Spacer()
            Button("查看改动") {
                model.editAction("edit-review", fields: ["request_id": request.id, "decision": "preview"])
            }.accessibilityLabel("查看改动 " + request.path)
        }.accessibilityElement(children: .contain)
    }

    private func fragment(_ title: String, _ text: String) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title).font(.system(size: 13, weight: .semibold))
            Text(verbatim: text.isEmpty ? "（空）" : text)
                .font(.system(.callout, design: .monospaced)).textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}
