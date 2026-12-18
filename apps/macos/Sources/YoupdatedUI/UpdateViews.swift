import AppKit
import SwiftUI
import YoupdatedKit

/// The app's windows, by `Window` id
public enum WindowID {
    public static let main = "main"
    public static let update = "update"
    public static let whatsNew = "whats-new"
    public static let welcome = "welcome"
}

/// Opens Software Update for ``update``: in the feed's card, Settings → About
struct UpdateButton: View {
    let update: AppUpdate
    var prominent = true
    @Environment(AppModel.self) private var model
    @Environment(Updater.self) private var updater
    @Environment(\.openWindow) private var openWindow

    var body: some View {
        let button = Button(updater.busy ? String(localized: "Installing…") : String(localized: "Update…")) {
            updater.prepare(update, model: model)
            openWindow(id: WindowID.update)
            NSApp.activate()
        }
        if prominent {
            button.buttonStyle(.borderedProminent).clickable()
        } else {
            button
        }
    }
}

/// Software Update: what's in the new version, Install and Relaunch
public struct UpdateWindowView: View {
    @Environment(AppModel.self) private var model
    @Environment(Updater.self) private var updater
    @Environment(\.dismissWindow) private var dismissWindow

    public init() {}

    public var body: some View {
        Group {
            if let update = updater.update {
                VStack(spacing: 0) {
                    ReleaseHeader(
                        title: String(localized: "Youpdated \(update.version) is available"),
                        subtitle: subtitle(update))
                    Divider()
                    ReleaseNotesView(
                        notes: updater.release?.notes ?? update.notes,
                        loading: updater.loadingNotes && updater.release == nil,
                        trimmed: updater.release == nil && !updater.loadingNotes,
                        page: page(update))
                    Divider()
                    footer(update)
                        .padding(16)
                }
            } else {
                ContentUnavailableView(String(localized: "Youpdated is up to date"), systemImage: "checkmark.circle")
            }
        }
        .pointingButtons()
        .frame(minWidth: UpdateWindow.minimum.width, idealWidth: UpdateWindow.size.width,
               minHeight: UpdateWindow.minimum.height, idealHeight: UpdateWindow.size.height)
    }

    private func subtitle(_ update: AppUpdate) -> String {
        let installed = String(localized: "You have \(model.appVersion).")
        guard let date = updater.release?.published ?? update.published else { return installed }
        return installed + " " + String(localized: "Released \(date.formatted(date: .long, time: .omitted)).")
    }

    private func page(_ update: AppUpdate) -> URL {
        updater.release?.url.flatMap(URL.init(string:)) ?? update.releaseURL ?? AppUpdate.releasePage(version: update.version)
    }

    @ViewBuilder private func footer(_ update: AppUpdate) -> some View {
        switch updater.phase {
        case .idle:
            VStack(alignment: .leading, spacing: 10) {
                if let note = blockerNote {
                    Label(note, systemImage: "info.circle")
                        .font(.callout)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                HStack {
                    Link(String(localized: "Release Page"), destination: page(update))
                        .buttonStyle(.hoverLink)
                    Spacer()
                    Button(String(localized: "Later")) { dismissWindow(id: WindowID.update) }
                        .keyboardShortcut(.cancelAction)
                    Button(updater.blocker == nil ? String(localized: "Install and Relaunch") : String(localized: "Download")) {
                        updater.install(model: model)
                    }
                    .keyboardShortcut(.defaultAction)
                    .disabled(updater.loadingNotes)
                }
            }
        case .downloading(let fraction):
            HStack(spacing: 12) {
                if let fraction {
                    ProgressView(value: fraction) {
                        Text(String(localized: "Downloading… \(fraction.formatted(.percent.precision(.fractionLength(0))))"))
                    }
                } else {
                    ProgressView { Text(String(localized: "Downloading…")) }
                        .progressViewStyle(.linear)
                }
                Button(String(localized: "Cancel")) { updater.cancel() }
                    .keyboardShortcut(.cancelAction)
            }
        case .installing:
            ProgressView { Text(String(localized: "Installing…")) }
                .progressViewStyle(.linear)
        case .relaunching:
            ProgressView { Text(String(localized: "Relaunching…")) }
                .progressViewStyle(.linear)
        case .opened(let file):
            VStack(alignment: .leading, spacing: 10) {
                Text(String(localized: "The update is open in Finder. Quit Youpdated before installing."))
                    .fixedSize(horizontal: false, vertical: true)
                HStack {
                    Button(String(localized: "Show in Finder")) { NSWorkspace.shared.activateFileViewerSelecting([file]) }
                    Spacer()
                    Button(String(localized: "Quit Youpdated")) { NSApp.terminate(nil) }
                        .keyboardShortcut(.defaultAction)
                }
            }
        case .failed(let message):
            VStack(alignment: .leading, spacing: 10) {
                Label(message, systemImage: "exclamationmark.triangle")
                    .foregroundStyle(.red)
                    .fixedSize(horizontal: false, vertical: true)
                HStack {
                    Link(String(localized: "Download from the Release Page"), destination: page(update))
                        .buttonStyle(.hoverLink)
                    Spacer()
                    Button(String(localized: "Try Again")) { updater.install(model: model) }
                        .keyboardShortcut(.defaultAction)
                }
            }
        }
    }

    private var blockerNote: String? {
        switch updater.blocker {
        case nil: nil
        case .development: String(localized: "A development build can't replace itself: the download opens instead.")
        case .translocated: String(localized: "Move Youpdated to the Applications folder so it can install updates. For now, the download will open.")
        case .readOnlyVolume: String(localized: "Youpdated is running from a disk image. Drag it to Applications so it can install updates itself.")
        case .notWritable: String(localized: "Youpdated can't replace itself in this folder, so the download opens for manual installation.")
        case .noChecksum: String(localized: "Youpdated couldn't check this download against the release!")
        }
    }
}

/// What's New after an update
public struct WhatsNewView: View {
    @Environment(Updater.self) private var updater
    @Environment(\.dismissWindow) private var dismissWindow

    public init() {}

    public var body: some View {
        Group {
            if let whatsNew = updater.whatsNew {
                VStack(spacing: 0) {
                    ReleaseHeader(
                        title: String(localized: "What's New in Youpdated \(whatsNew.version)"),
                        subtitle: String(localized: "Youpdated was updated to \(whatsNew.version)."))
                    Divider()
                    ReleaseNotesView(
                        notes: whatsNew.notes, loading: whatsNew.loading && whatsNew.notes == nil,
                        trimmed: !whatsNew.loading, page: whatsNew.page)
                    Divider()
                    HStack {
                        Link(String(localized: "Release Page"), destination: whatsNew.page)
                            .buttonStyle(.hoverLink)
                        Spacer()
                        Button(String(localized: "Continue")) { dismissWindow(id: WindowID.whatsNew) }
                            .keyboardShortcut(.defaultAction)
                    }
                    .padding(16)
                }
            } else {
                ContentUnavailableView(String(localized: "Nothing new"), systemImage: "sparkles")
            }
        }
        .pointingButtons()
        .frame(minWidth: UpdateWindow.minimum.width, idealWidth: UpdateWindow.size.width,
               minHeight: UpdateWindow.minimum.height, idealHeight: UpdateWindow.size.height)
    }
}

struct ReleaseHeader: View {
    let title: String
    let subtitle: String

    var body: some View {
        HStack(spacing: 14) {
            Image(nsImage: NSApp.applicationIconImage)
                .resizable()
                .frame(width: 64, height: 64)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 4) {
                Text(title).font(.title2.bold())
                Text(subtitle).foregroundStyle(.secondary)
            }
            Spacer(minLength: 0)
        }
        .padding(20)
    }
}

struct ReleaseNotesView: View {
    let notes: String?
    let loading: Bool
    let trimmed: Bool
    let page: URL

    var body: some View {
        let blocks = ReleaseNotes.blocks(notes)
        ScrollView {
            VStack(alignment: .leading, spacing: 8) {
                if loading {
                    ProgressView().controlSize(.small).frame(maxWidth: .infinity)
                } else if blocks.isEmpty {
                    Text(String(localized: "This release has no notes."))
                        .foregroundStyle(.secondary)
                } else {
                    ForEach(Array(blocks.enumerated()), id: \.offset) { index, block in
                        NoteBlockView(block: block)
                            .padding(.top, block.kind == .heading && index > 0 ? 8 : 0)
                    }
                    if trimmed && notes?.hasSuffix("…") == true {
                        Link(String(localized: "Read the rest on the release page"), destination: page)
                            .buttonStyle(.hoverLink)
                            .font(.callout)
                    }
                }
            }
            .textSelection(.enabled)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(20)
        }
    }
}

public enum UpdateWindow {
    public static let size = CGSize(width: 540, height: 620)
    public static let minimum = CGSize(width: 460, height: 440)
}
