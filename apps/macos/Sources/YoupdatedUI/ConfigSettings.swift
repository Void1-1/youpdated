import AppKit
import SwiftUI
import YoupdatedKit

/// The Settings pane that's showing, and the config its options are for
@MainActor
@Observable
public final class SettingsNavigation {
    public var pane: SettingsView.Pane
    public var config: AppModel.ID?

    public init(pane: SettingsView.Pane = .general) {
        self.pane = pane
    }

    var isPerConfig: Bool { [.general, .view, .notifications, .privacy, .configs].contains(pane) }

    func model(_ configs: ConfigsModel?, fallback: AppModel) -> AppModel {
        configs?.model(config) ?? fallback
    }
}

/// The part of a pane's form that's for one config, under a heading that picks it
struct ConfigPart<Content: View>: View {
    var note: String?
    @ViewBuilder let content: Content
    @Environment(AppModel.self) private var model
    @Environment(ConfigsModel.self) private var configs: ConfigsModel?
    @Environment(ConfigWindows.self) private var windows: ConfigWindows?
    @Environment(SettingsNavigation.self) private var navigation: SettingsNavigation?

    var body: some View {
        if let configs, configs.isOn {
            PartHeading(note: note, line: ConfigBadge.color(model.configName)) {
                Text(String(localized: "Only for")).accessibilityHidden(true)
                ConfigBadge(model.configName, size: 20).padding(.trailing, -8)
                Menu(model.configName.display) {
                    Picker(String(localized: "Settings for"), selection: Binding(
                        get: { model.id }, set: { navigation?.config = $0 }
                    )) {
                        ForEach(configs.models) { Text($0.configName.display).tag($0.id) }
                    }
                    .pickerStyle(.inline)
                    .labelsHidden()
                }
                .menuStyle(.button)
                .buttonStyle(.bordered)
                .fixedSize()
                .clickable()
                .accessibilityLabel(String(localized: "Settings for \(model.configName.display)"))
            }
            if configs.isLocked(model) || !model.isRunning {
                let name = model.configName.display, locked = configs.isLocked(model)
                Section {
                    LabeledContent {
                        Button(String(localized: "Open \(name)…")) { windows?.open(model) }
                    } label: {
                        Label(locked ? String(localized: "\(name) is locked. Open it to change its settings.")
                              : String(localized: "\(name) is closed. Open it to change its settings."),
                              systemImage: locked ? "lock.fill" : "macwindow")
                    }
                }
            } else {
                content
            }
        } else {
            content
        }
    }
}

/// The part of a pane's form that's for the whole app
struct AllConfigsPart<Content: View>: View {
    @ViewBuilder let content: Content
    @Environment(ConfigsModel.self) private var configs: ConfigsModel?

    var body: some View {
        if configs?.isOn == true {
            PartHeading(line: nil) { Text(String(localized: "For All Configs")) }
        }
        content
    }
}

/// The title of a part's first section
struct FirstSectionTitle: View {
    let text: String
    @Environment(ConfigsModel.self) private var configs: ConfigsModel?

    var body: some View {
        if configs?.isOn == true {
            Text(text).font(.headline).foregroundStyle(.primary).padding(.top, 12)
        } else {
            Text(text)
        }
    }
}

@MainActor
@Observable
final class PartSpan {
    private(set) var length: CGFloat = 0
    @ObservationIgnored private var top: CGFloat = 0
    @ObservationIgnored private var bottom: CGFloat = 0
    @ObservationIgnored private var measuring = false

    func starts(at top: CGFloat) {
        self.top = top
        measure()
    }

    func ends(at bottom: CGFloat) {
        self.bottom = bottom
        measure()
    }

    private func measure() {
        guard !measuring else { return }
        measuring = true
        Task {
            measuring = false
            let length = max(bottom - top, 0)
            if abs(length - self.length) > 0.5 { self.length = length }
        }
    }
}

private struct MeasuresParts: ViewModifier {
    @State private var span = PartSpan()

    func body(content: Content) -> some View { content.environment(span) }
}

extension View {
    func measuresParts() -> some View { modifier(MeasuresParts()) }
}

/// Ends a `ConfigPart` that no `AllConfigsPart` follows
struct ConfigPartEnd: View {
    @Environment(PartSpan.self) private var span: PartSpan?

    var body: some View {
        Section {} footer: {
            Color.clear.frame(height: 1)
                .onGeometryChange(for: CGFloat.self) { $0.frame(in: .global).minY } action: { span?.ends(at: $0) }
        }
    }
}

private struct PartHeading<Title: View>: View {
    var note: String?
    let line: Color?
    @ViewBuilder let title: Title
    @Environment(PartSpan.self) private var span: PartSpan?

    var body: some View {
        Section {} header: {
            VStack(alignment: .leading, spacing: 4) {
                HStack(spacing: 8) { title }
                    .font(.title3.weight(.semibold))
                    .foregroundStyle(.primary)
                if let note {
                    Text(note).font(.caption).foregroundStyle(.secondary)
                }
            }
            .onGeometryChange(for: CGFloat.self) { $0.frame(in: .global).minY } action: { y in
                if line == nil { span?.ends(at: y) } else { span?.starts(at: y) }
            }
            .overlay(alignment: .topLeading) {
                if let line, let span {
                    Capsule().fill(line)
                        .frame(width: 3, height: max(span.length - 14, 0))
                        .offset(x: -20)
                        .allowsHitTesting(false)
                        .accessibilityHidden(true)
                }
            }
            .accessibilityElement(children: .contain)
            .accessibilityAddTraits(.isHeader)
        }
    }
}

/// Settings → Advanced → Use multiple configs
struct MultipleConfigsSection: View {
    @Environment(ConfigsModel.self) private var configs: ConfigsModel?
    @Environment(ConfigWindows.self) private var windows: ConfigWindows?
    @Environment(SettingsNavigation.self) private var navigation: SettingsNavigation?
    @State private var sheet: TurnOffSheet?
    @State private var picked: ConfigName?
    @State private var error: String?

    enum TurnOffSheet: String, Identifiable { case merge, choose; var id: String { rawValue } }

    var body: some View {
        if let configs, configs.isAvailable {
            Section {
                Toggle(String(localized: "Use multiple configs"), isOn: Binding(
                    get: { configs.isOn },
                    set: { on in if on { Task { await configs.turnOn() } } else { turnOff(configs) } }
                ))
                if configs.isOn {
                    LabeledContent(configs.models.map(\.configName.display).formatted(.list(type: .and, width: .narrow))) {
                        Button(String(localized: "Manage Configs…")) { navigation?.pane = .configs }
                    }
                } else if let problem = configs.defaultError {
                    Label(problem, systemImage: "exclamationmark.triangle.fill")
                        .symbolRenderingMode(.multicolor)
                    Picker(String(localized: "Default config"), selection: Binding(
                        get: { picked }, set: { name in if let name { choose(name, configs) } }
                    )) {
                        Text(String(localized: "Choose…")).tag(ConfigName?.none)
                        ForEach(names(configs), id: \.self) { Text($0.display).tag(ConfigName?.some($0)) }
                    }
                }
                if let error {
                    Text(error).font(.caption).foregroundStyle(.red)
                }
            } footer: {
                Text(LocalizedStringKey(footer(configs)))
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .multilineTextAlignment(.trailing)
            }
            .sheet(item: $sheet) { sheet in
                switch sheet {
                case .merge: MergeSheet { finish(configs) }
                case .choose: ChooseDefaultSheet { finish(configs) }
                }
            }
        }
    }

    private func names(_ configs: ConfigsModel) -> [ConfigName] {
        let named = configs.configs.filter(\.exists).compactMap { ConfigName($0.name) }
        return named.contains(.default) ? named : [.default] + named
    }

    private func footer(_ configs: ConfigsModel) -> String {
        if configs.isOn {
            return String(localized: "Close a tab to put a config away, and reopen it from the View menu.")
        }
        let others = configs.configs.filter { $0.exists && !$0.default }.map { "`\($0.name)`" }
        if others.isEmpty {
            return String(localized: "Keep separate sets of follows, each with its own history and passphrase.")
        }
        return String(localized: "Youpdated shows only your default config.\nYou also have: \(others.formatted(.list(type: .and))).")
    }

    private func choose(_ name: ConfigName, _ configs: ConfigsModel) {
        picked = name
        error = nil
        Task {
            do { try await configs.makeDefault(name) } catch { self.error = error.localizedDescription }
            picked = nil
        }
    }

    private func turnOff(_ configs: ConfigsModel) {
        let others = configs.otherTabs
        guard !others.isEmpty else {
            Task { await configs.turnOff() }
            return
        }
        let alert = TurnOffAlert.make(open: others.map(\.configName.display), into: configs.defaultTitle)
        let answer: (NSApplication.ModalResponse) -> Void = { response in
            switch TurnOffAlert.choice(response) {
            case .close: finish(configs)
            case .merge: sheet = .merge
            case .choose: sheet = .choose
            case .cancel: break
            }
        }
        if let window = NSApp.keyWindow {
            alert.beginSheetModal(for: window, completionHandler: answer)
        } else {
            answer(alert.runModal())
        }
    }

    private func finish(_ configs: ConfigsModel) {
        Task {
            await configs.turnOff()
            windows?.open(configs.primary)
        }
    }
}

/// Turning off multiple configs while others are open
@MainActor
public enum TurnOffAlert {
    enum Choice { case close, merge, choose, cancel }

    public static func make(open: [String], into name: String) -> NSAlert {
        let alert = NSAlert()
        alert.messageText = String(localized: "Turn off multiple configs?")
        let names = open.formatted(.list(type: .and))
        alert.informativeText = open.count == 1
            ? String(localized: "\(names) is open. With this off, Youpdated shows only one config.")
            : String(localized: "\(names) are open. With this off, Youpdated shows only one config.")
        alert.addButton(withTitle: open.count == 1 ? String(localized: "Save and Close It") : String(localized: "Save and Close Them"))
        alert.addButton(withTitle: String(localized: "Merge into \(name)…"))
        alert.addButton(withTitle: String(localized: "Choose a New Default…"))
        alert.addButton(withTitle: String(localized: "Cancel")).keyEquivalent = "\u{1b}"
        return alert
    }

    static func choice(_ response: NSApplication.ModalResponse) -> Choice {
        switch response.rawValue - NSApplication.ModalResponse.alertFirstButtonReturn.rawValue {
        case 0: .close
        case 1: .merge
        case 2: .choose
        default: .cancel
        }
    }
}

/// Settings → Configs
struct ConfigsSettings: View {
    @Environment(ConfigsModel.self) private var configs: ConfigsModel?
    @Environment(SettingsNavigation.self) private var navigation: SettingsNavigation?
    @State private var selection: AppModel.ID?
    @State private var merging: AppModel?
    @State private var creating = false
    @State private var removing: AppModel?
    @State private var error: String?

    var body: some View {
        if let configs {
            let selected = configs.model(navigation?.config ?? selection) ?? configs.primary
            Form {
                Section {
                    VStack(spacing: 0) {
                        ForEach(Array(configs.models.enumerated()), id: \.element.id) { index, model in
                            Button { select(model.id) } label: {
                                ConfigListRow(model: model, selected: model === selected)
                            }
                            .buttonStyle(.plain)
                            .clickable()
                            .accessibilityAddTraits(model === selected ? .isSelected : [])
                            .contextMenu {
                                Button(String(localized: "Make Default")) { makeDefault(model, configs) }
                                    .disabled(model === configs.primary && configs.defaultError == nil)
                                Divider()
                                MoveConfigButtons(model: model)
                                Divider()
                                if configs.hasSeveral {
                                    Button(String(localized: "Merge Config…")) { merging = model }
                                }
                                Button(String(localized: "Delete Config…"), role: .destructive) { removing = model }
                                    .disabled(model.configName == .default)
                            }
                            .accessibilityActions { MoveConfigButtons(model: model) }
                            .reorders(index, of: configs.models.count, step: ConfigListRow.height, axis: .vertical) {
                                configs.move(model, toPlaceOf: configs.models[$0])
                            }
                        }
                    }
                    HStack(spacing: 0) {
                        Button { creating = true } label: { Image(systemName: "plus").frame(width: 22, height: 18) }
                            .clickable()
                            .help(String(localized: "New Config"))
                            .accessibilityLabel(String(localized: "New Config"))
                        Divider().frame(height: 14)
                        Button { removing = selected } label: { Image(systemName: "minus").frame(width: 22, height: 18) }
                            .clickable()
                            .help(String(localized: "Delete \(selected.configName.display)"))
                            .accessibilityLabel(String(localized: "Delete \(selected.configName.display)"))
                            .disabled(selected.configName == .default)
                        Spacer()
                        Button(String(localized: "Make Default")) { makeDefault(selected, configs) }
                            .clickable()
                            .disabled(selected === configs.primary && configs.defaultError == nil)
                    }
                    .buttonStyle(.borderless)
                    if let problem = error ?? configs.defaultError {
                        Text(problem).font(.caption).foregroundStyle(.red).textSelection(.enabled)
                    }
                } header: {
                    Text(String(localized: "Configs"))
                } footer: {
                    note(Text("\(Image(systemName: "star.fill")) \(configs.defaultTitle) is the default.\nChange it here or with `youpdated configs set-default NAME`."))
                }
                ConfigDetails(model: selected).id(selected.id)
                Section {
                    if configs.hasSeveral {
                        LabeledContent(String(localized: "Move its content to another config")) {
                            Button(String(localized: "Merge…")) { merging = selected }
                        }
                    }
                    LabeledContent(String(localized: "Encryption, locking, and proxy")) {
                        Button(String(localized: "Privacy Settings…")) {
                            navigation?.config = selected.id
                            navigation?.pane = .privacy
                        }
                    }
                }
            }
            .formStyle(.grouped)
            .toggleStyle(.pointingSwitch)
            .sheet(isPresented: $creating) { NewConfigSheet { select($0.id) } }
            .sheet(item: $merging) { MergeSheet(from: $0) {} }
            .confirmationDialog(
                String(localized: "Delete \(removing?.configName.display ?? "")?"),
                isPresented: Binding(get: { removing != nil }, set: { if !$0 { removing = nil } }),
                titleVisibility: .visible, presenting: removing
            ) { model in
                Button(String(localized: "Delete"), role: .destructive) { remove(model, configs) }
                Button(String(localized: "Cancel"), role: .cancel) {}
            } message: { _ in
                Text(String(localized: "Its content is deleted from this Mac. This can't be undone."))
            }
            .task { await configs.refresh() }
        }
    }

    private func select(_ id: AppModel.ID?) {
        selection = id
        navigation?.config = id
    }

    private func makeDefault(_ model: AppModel, _ configs: ConfigsModel) {
        attempt { try await configs.makeDefault(model.configName) }
    }

    private func remove(_ model: AppModel, _ configs: ConfigsModel) {
        attempt {
            let shown = (navigation?.config ?? selection) == model.id
            try await configs.remove(model)
            if shown { select(nil) }
        }
    }

    private func attempt(_ change: @escaping () async throws -> Void) {
        error = nil
        Task {
            do { try await change() } catch { self.error = error.localizedDescription }
        }
    }
}

private func note(_ text: Text) -> some View {
    text
        .font(.caption)
        .foregroundStyle(.secondary)
        .multilineTextAlignment(.leading)
        .frame(maxWidth: .infinity, alignment: .leading)
}

private struct ConfigListRow: View {
    static let height: CGFloat = 44
    let model: AppModel
    let selected: Bool
    @Environment(ConfigsModel.self) private var configs: ConfigsModel?

    var body: some View {
        HStack(spacing: 10) {
            ConfigBadge(model.configName, size: 28)
            VStack(alignment: .leading, spacing: 1) {
                HStack(spacing: 6) {
                    Text(model.configName.display).fontWeight(.medium)
                    if model === configs?.primary && configs?.defaultError == nil {
                        Image(systemName: "star.fill")
                            .font(.caption2)
                            .foregroundStyle(selected ? AnyShapeStyle(.white) : AnyShapeStyle(.yellow))
                            .accessibilityLabel(String(localized: "The default"))
                    }
                }
                Text(summary)
                    .font(.caption)
                    .foregroundStyle(selected ? AnyShapeStyle(.white.opacity(0.85)) : AnyShapeStyle(.secondary))
            }
            Spacer()
            if configs?.isEncrypted(model) == true {
                let locked = configs?.isLocked(model) == true
                Image(systemName: locked ? "lock.fill" : "lock.open.fill")
                    .foregroundStyle(selected ? AnyShapeStyle(.white) : AnyShapeStyle(.secondary))
                    .accessibilityLabel(locked ? String(localized: "Locked") : String(localized: "Unlocked"))
            }
            if let digit = configs?.shortcut(model) {
                Text(verbatim: "⌃\(digit)")
                    .font(.caption.monospacedDigit())
                    .foregroundStyle(selected ? AnyShapeStyle(.white.opacity(0.85)) : AnyShapeStyle(.secondary))
                    .help(String(localized: "To open. Drag to reorder."))
            }
        }
        .foregroundStyle(selected ? AnyShapeStyle(.white) : AnyShapeStyle(.primary))
        .padding(.horizontal, 8)
        .frame(height: Self.height)
        .background {
            if selected { RoundedRectangle(cornerRadius: 6, style: .continuous).fill(Color.accentColor) }
        }
        .contentShape(Rectangle())
    }

    private var summary: String {
        guard let configs else { return "" }
        if let error = configs.info(model)?.error { return error }
        var parts: [String] = []
        let encrypted = configs.isEncrypted(model)
        if encrypted { parts.append(String(localized: "Encrypted")) }
        if configs.opensAtLaunch(model) { parts.append(String(localized: "Opens at launch")) }
        if configs.checksWhenClosed(model) {
            parts.append(String(localized: "Checks when closed"))
        } else {
            parts.append(encrypted ? String(localized: "Checks only while unlocked") : String(localized: "Checks only while open"))
        }
        return parts.joined(separator: " · ")
    }
}

/// The selected config's name and options
private struct ConfigDetails: View {
    let model: AppModel
    @Environment(ConfigsModel.self) private var configs: ConfigsModel?
    @State private var name = ""
    @State private var renaming = false
    @State private var error: String?

    private var edited: Bool { ConfigName(name) != model.configName && !name.isEmpty }

    var body: some View {
        if let configs {
            Section {
                if model.configName == .default {
                    LabeledContent(String(localized: "Name"), value: model.configName.display)
                } else {
                    HStack {
                        TextField(String(localized: "Name"), text: $name)
                            .autocorrectionDisabled()
                            .onSubmit { rename(configs) }
                            .disabled(renaming)
                        if edited {
                            Button(String(localized: "Rename")) { rename(configs) }.disabled(renaming)
                        }
                    }
                }
                if let error {
                    Text(error).font(.caption).foregroundStyle(.red)
                }
                LabeledContent(String(localized: "File"), value: "configs/\(model.configName.value).yaml")
                Toggle(String(localized: "Open at launch"), isOn: Binding(
                    get: { configs.opensAtLaunch(model) }, set: { configs.setOpensAtLaunch($0, model) }))
                Toggle(String(localized: "Check while its tab is closed"), isOn: Binding(
                    get: { configs.checksWhenClosed(model) }, set: { on in Task { await configs.setChecksWhenClosed(on, model) } }))
            } header: {
                Text(model.configName.display)
            } footer: {
                note(Text(LocalizedStringKey(footer(configs))))
            }
            .onAppear { name = model.configName.display }
            .onChange(of: model.configName) { name = model.configName.display }
        }
    }

    private func rename(_ configs: ConfigsModel) {
        guard edited, !renaming else { return }
        renaming = true
        error = nil
        Task {
            do { try await configs.rename(model, to: name) } catch { self.error = error.localizedDescription }
            renaming = false
        }
    }

    private func footer(_ configs: ConfigsModel) -> String {
        let title = model.configName.display
        if model.configName == .default {
            let fixed = String(localized: "Default can't be renamed.")
            guard model !== configs.primary else { return fixed }
            return fixed + "\n" + String(localized: "\(configs.defaultTitle) is the default now, this can be left empty.")
        }
        let renames = String(localized: "Renaming \(title) also renames `\(model.configName.value)` on the command line.")
        let closed = switch (configs.isEncrypted(model), configs.checksWhenClosed(model)) {
        case (true, false):
            String(localized: "It's encrypted, so it checks only while open and unlocked.")
            // todo: determine whether to keep: \nEnable this to keep it unlocked and checking after it's closed.
        case (true, true):
            String(localized: "It stays unlocked, checking and notifying, after it's closed.")
        case (false, true):
            String(localized: "It isn't encrypted, so it keeps checking and notifying after it's closed.")
        case (false, false):
            String(localized: "It checks only while it's open.")
        }
        return renames + "\n" + closed
    }
}

/// File → New Config…, + in the tab bar, and + in Settings → Configs
public struct NewConfigSheet: View {
    let draft: Draft?
    let source: AppModel?
    var created: (AppModel) -> Void
    @Environment(ConfigsModel.self) private var configs: ConfigsModel?
    @Environment(ConfigWindows.self) private var windows: ConfigWindows?
    @Environment(WindowState.self) private var window: WindowState?
    @Environment(\.dismiss) private var dismiss
    @State private var name = ""
    @State private var encrypts = false
    @State private var passphrase = ""
    @State private var verify = ""
    @State private var remember = false
    @State private var working = false
    @State private var error: String?

    public init(draft: Draft? = nil, from source: AppModel? = nil, created: @escaping (AppModel) -> Void = { _ in }) {
        self.draft = draft
        self.source = source
        self.created = created
        if case .file(let url) = draft { _name = State(initialValue: Self.name(for: url)) }
    }

    static func name(for file: URL) -> String {
        let folder = file.deletingLastPathComponent().lastPathComponent.lowercased()
        let name = folder.split { !($0.isASCII && ($0.isLetter || $0.isNumber || $0 == "_")) }.joined(separator: "-")
        return ConfigName(name)?.display ?? ""
    }

    private var valid: ConfigName? { ConfigName(name) }
    private var mismatch: Bool { !verify.isEmpty && passphrase != verify }

    public var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            VStack(alignment: .leading, spacing: 4) {
                Text(String(localized: "New Config")).font(.headline)
                if let purpose { Text(purpose).font(.callout).foregroundStyle(.secondary).lineLimit(2) }
            }
            .padding([.horizontal, .top], 20)
            form
            HStack {
                if source != nil, draft == nil, configs?.hasSeveral == true, let windows {
                    Button(String(localized: "Open Existing…")) {
                        dismiss()
                        Task {
                            try? await Task.sleep(for: ConfigWindows.handover)
                            windows.listShown = windows.layout.front?.id
                        }
                    }
                }
                Spacer()
                if working { ProgressView().controlSize(.small) }
                Button(String(localized: "Cancel"), role: .cancel) { cancel() }.keyboardShortcut(.cancelAction)
                Button(createTitle, action: create)
                    .buttonStyle(.borderedProminent)
                    .clickable()
                    .keyboardShortcut(.defaultAction)
                    .disabled(!ready)
            }
            .padding(.horizontal, 20)
            .padding(.bottom, 16)
        }
        .frame(width: 440)
        .pointingButtons()
        .interactiveDismissDisabled(working)
    }

    /// What happens with the draft
    private var purpose: String? {
        switch draft {
        case .add(let text, _, let name, _, _): String(localized: "It will follow \(name ?? text).")
        case .file(let url): String(localized: "It will follow what's in \(url.lastPathComponent).")
        case nil: nil
        }
    }

    private var createTitle: String {
        switch draft {
        case .add: String(localized: "Create and Follow")
        case .file: String(localized: "Create and Import")
        case nil: String(localized: "Create")
        }
    }

    private func cancel() {
        window?.draft = nil
        dismiss()
        guard let draft, let source, let windows else { return }
        Task {
            try? await Task.sleep(for: ConfigWindows.handover)
            windows.resume(draft, in: source, shownIn: source, window ?? windows.state(source), forNew: true)
        }
    }

    @ViewBuilder private var form: some View {
        Form {
            Section {
                TextField(String(localized: "Name"), text: $name, prompt: Text(String(localized: "Work")))
                    .autocorrectionDisabled()
                    .onSubmit(create)
            } footer: {
                let shown = valid?.value ?? "work"
                note(Text("Saved as `configs/\(shown).yaml`, with its own history.\nFor the command line: `youpdated check -c \(shown)`."))
            }
            if configs?.primary.canEncrypt == true {
                Section {
                    Toggle(String(localized: "Encrypt with a passphrase"), isOn: $encrypts)
                    if encrypts {
                        SecureField(String(localized: "Passphrase"), text: $passphrase, prompt: Text(String(localized: "Enter a passphrase")))
                        SecureField(String(localized: "Verify"), text: $verify, prompt: Text(String(localized: "Enter it again")))
                        Toggle(String(localized: "Remember on this computer"), isOn: $remember)
                    }
                } footer: {
                    note(Text(encrypts
                         ? String(localized: "It locks and unlocks on its own, separate from your other configs.\nThere is no recovery if you forget the passphrase.")
                         : String(localized: "It locks and unlocks on its own, separate from your other configs.")))
                }
            }
            if let problem = error ?? (mismatch ? String(localized: "The passphrases don't match.") : nil) {
                Text(problem).font(.callout).foregroundStyle(.red)
            }
        }
        .formStyle(.grouped)
        .toggleStyle(.pointingSwitch)
        .fixedSize(horizontal: false, vertical: true)
    }

    private var ready: Bool {
        !name.isEmpty && !working && (!encrypts || (!passphrase.isEmpty && passphrase == verify))
    }

    private func create() {
        guard ready, let configs else { return }
        working = true
        error = nil
        Task {
            do {
                let model = try await configs.create(name, passphrase: encrypts ? passphrase : nil, remember: remember)
                window?.draft = nil
                dismiss()
                created(model)
                if let draft { windows?.finish(draft, in: model, configs) } else { windows?.open(model) }
            } catch {
                self.error = error.localizedDescription
            }
            working = false
        }
    }
}

/// Choose a New Default…, when turning multiple configs off
struct ChooseDefaultSheet: View {
    let done: () -> Void
    @Environment(ConfigsModel.self) private var configs: ConfigsModel?
    @Environment(\.dismiss) private var dismiss
    @State private var choice: AppModel.ID?
    @State private var working = false
    @State private var error: String?

    var body: some View {
        if let configs {
            let others = configs.models.filter { $0 !== configs.primary }
            VStack(alignment: .leading, spacing: 12) {
                Text(String(localized: "Choose a new default")).font(.headline)
                Text(LocalizedStringKey(String(localized: "Youpdated will show only this config.")))
                    .fixedSize(horizontal: false, vertical: true)
                Picker(String(localized: "Default"), selection: $choice) {
                    ForEach(others) { Text($0.configName.display).tag(AppModel.ID?.some($0.id)) }
                }
                .pickerStyle(.radioGroup)
                .labelsHidden()
                if let error { Text(error).font(.callout).foregroundStyle(.red) }
                HStack {
                    if working { ProgressView().controlSize(.small) }
                    Spacer()
                    Button(String(localized: "Cancel"), role: .cancel) { dismiss() }.keyboardShortcut(.cancelAction)
                    Button(String(localized: "Make Default and Turn Off")) { choose(configs) }
                        .keyboardShortcut(.defaultAction)
                        .disabled(choice == nil || working)
                }
            }
            .padding(20)
            .frame(width: 400)
            .pointingButtons()
            .interactiveDismissDisabled(working)
            .onAppear { choice = choice ?? others.first?.id }
        }
    }

    private func choose(_ configs: ConfigsModel) {
        guard let model = configs.model(choice) else { return }
        working = true
        Task {
            do {
                try await configs.makeDefault(model.configName)
                dismiss()
                done()
            } catch {
                self.error = error.localizedDescription
            }
            working = false
        }
    }
}

/// Merges configs into the default when turning multiple configs off, or one into any other from Settings → Configs
public struct MergeSheet: View {
    let source: AppModel?
    let done: () -> Void
    @State private var into: AppModel.ID?
    @Environment(ConfigsModel.self) private var configs: ConfigsModel?
    @Environment(ConfigWindows.self) private var windows: ConfigWindows?
    @Environment(\.dismiss) private var dismiss
    @State private var chosen: Set<AppModel.ID> = []
    @State private var passphrases: [AppModel.ID: String] = [:]
    @State private var delete = false
    @State private var preview: [MergedConfig] = []
    @State private var working = false
    @State private var error: String?
    @State private var warnings: [String] = []

    public init(from source: AppModel? = nil, done: @escaping () -> Void) {
        self.source = source
        self.done = done
    }

    private func target(_ configs: ConfigsModel) -> AppModel {
        guard let source else { return configs.primary }
        return configs.model(into) ?? (configs.primary === source ? configs.models.first { $0 !== source } : nil) ?? configs.primary
    }

    public var body: some View {
        if let configs {
            let target = target(configs), into = target.configName.display
            let others = source.map { [$0] } ?? configs.models.filter { $0 !== target }
            VStack(alignment: .leading, spacing: 0) {
                VStack(alignment: .leading, spacing: 6) {
                    Text(source.map { String(localized: "Merge \($0.configName.display) into another config") }
                         ?? String(localized: "Merge into \(into)")).font(.headline)
                    Text(String(localized: "Content will be added to \(into).\nOther settings aren't transferred."))
                        .font(.callout)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .padding([.horizontal, .top], 20)
                Form {
                    Section {
                        if let source {
                            Picker(String(localized: "Merge into"), selection: Binding(
                                get: { target.id }, set: { self.into = $0 }
                            )) {
                                ForEach(configs.models.filter { $0 !== source }) { Text($0.configName.display).tag($0.id) }
                            }
                            .disabled(working)
                        }
                        ForEach(others) { model in
                            if source == nil {
                                Toggle(isOn: Binding(
                                    get: { chosen.contains(model.id) },
                                    set: { on in if on { chosen.insert(model.id) } else { chosen.remove(model.id) } }
                                )) {
                                    HStack(spacing: 8) {
                                        ConfigBadge(model.configName, size: 18)
                                        Text(model.configName.display)
                                        if configs.isLocked(model) {
                                            Image(systemName: "lock.fill").foregroundStyle(.secondary).font(.caption)
                                                .accessibilityLabel(String(localized: "Locked"))
                                        }
                                    }
                                }
                            }
                            if chosen.contains(model.id), configs.mergeSource(model) == nil {
                                SecureField(String(localized: "\(model.configName.display)'s passphrase"), text: Binding(
                                    get: { passphrases[model.id] ?? "" }, set: { passphrases[model.id] = $0 }),
                                    prompt: Text(String(localized: "Enter its passphrase")))
                            }
                        }
                        if configs.isLocked(target) {
                            LabeledContent {
                                if let windows {
                                    Button(String(localized: "Unlock…")) { UnlockDialog.unlock([target], configs, windows) }
                                }
                            } label: {
                                Label(String(localized: "Unlock \(into) first."), systemImage: "lock.fill").foregroundStyle(.orange)
                            }
                        }
                        if exposed(configs, others, target) {
                            Label(String(localized: "\(into) isn't encrypted. The merged content will be readable without a passphrase."),
                                  systemImage: "exclamationmark.triangle.fill")
                                .foregroundStyle(.orange)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        if let error {
                            Text(error).foregroundStyle(.red).fixedSize(horizontal: false, vertical: true)
                        }
                    } footer: {
                        if !preview.isEmpty { note(Text(summary(into))) }
                    }
                    Section {
                        Picker(String(localized: "After Merging"), selection: $delete) {
                            Text(String(localized: "Save contents")).tag(false)
                            Text(String(localized: "Delete contents")).tag(true)
                        }
                        .disabled(others.contains { chosen.contains($0.id) && isKept($0, configs) })
                    }
                }
                .formStyle(.grouped)
                .toggleStyle(.pointingCheckbox)
                .fixedSize(horizontal: false, vertical: true)
                HStack {
                    if working { ProgressView().controlSize(.small) }
                    Spacer()
                    Button(String(localized: "Cancel"), role: .cancel) { dismiss() }.keyboardShortcut(.cancelAction)
                    Button(String(localized: "Merge")) { merge(configs, agreed: false) }
                        .keyboardShortcut(.defaultAction)
                        .disabled(working || !configs.canMerge(into: target) || sources(configs) == nil)
                }
                .padding(.horizontal, 20)
                .padding(.bottom, 16)
            }
            .frame(width: 460)
            .pointingButtons()
            .interactiveDismissDisabled(working)
            .onAppear { if chosen.isEmpty { chosen = Set((source.map { [$0] } ?? configs.otherTabs).map(\.id)) } }
            .onChange(of: chosen) {
                if others.contains(where: { chosen.contains($0.id) && isKept($0, configs) }) { delete = false }
            }
            .task(id: target.id) { if !configs.isEncrypted(target) { await configs.wake(target) } }
            .onChange(of: target.id) { old, _ in
                if let old = configs.model(old) { Task { await configs.rest(old) } }
            }
            .onDisappear { Task { await configs.rest(target) } }
            .task(id: [[target.id.uuidString], chosen.map(\.uuidString).sorted(), passphrases.values.sorted()]) { await look(configs) }
            .alert(String(localized: "Merge anyway?"), isPresented: Binding(
                get: { !warnings.isEmpty }, set: { if !$0 { warnings = [] } }
            )) {
                Button(String(localized: "Merge"), role: .destructive) { merge(configs, agreed: true) }
                Button(String(localized: "Cancel"), role: .cancel) {}
            } message: {
                Text(warnings.joined(separator: "\n\n"))
            }
        }
    }

    private func isKept(_ model: AppModel, _ configs: ConfigsModel) -> Bool {
        model.configName == .default || model === configs.primary
    }

    private func exposed(_ configs: ConfigsModel, _ others: [AppModel], _ target: AppModel) -> Bool {
        !configs.isEncrypted(target) && others.contains { chosen.contains($0.id) && configs.isEncrypted($0) }
    }

    private func sources(_ configs: ConfigsModel) -> [MergeSource]? {
        let models = configs.models.filter { chosen.contains($0.id) && $0 !== target(configs) }
        let sources = models.compactMap { configs.mergeSource($0, passphrase: passphrases[$0.id] ?? "") }
        return sources.isEmpty || sources.count < models.count ? nil : sources
    }

    private func summary(_ into: String) -> String {
        let added = preview.reduce(0) { $0 + $1.added.count }, already = preview.reduce(0) { $0 + $1.skipped.count }
        return already == 0
            ? String(localized: "Adds \(added) to what \(into) follows.")
            : String(localized: "Adds \(added) to what \(into) follows; \(already) already there.")
    }

    /// Counts what would be added
    private func look(_ configs: ConfigsModel) async {
        preview = []
        try? await Task.sleep(for: .milliseconds(500))
        guard !Task.isCancelled, let sources = sources(configs) else { return }
        let found = (try? await configs.previewMerge(sources, into: target(configs))) ?? []
        if !Task.isCancelled { preview = found }
    }

    private func merge(_ configs: ConfigsModel, agreed: Bool) {
        guard let sources = sources(configs), !working else { return }
        let target = target(configs)
        working = true
        error = nil
        Task {
            defer { working = false }
            do {
                if !agreed {
                    let found = try await configs.previewMerge(sources, into: target)
                    preview = found
                    let asks = Self.warnings(found, into: target.configName.display)
                    guard asks.isEmpty else {
                        warnings = asks
                        return
                    }
                }
                let merged = try await configs.merge(sources, into: target, delete: delete, allowPlaintext: agreed)
                dismiss()
                let kept = merged.compactMap(\.deleteError)
                if !kept.isEmpty {
                    let alert = NSAlert()
                    alert.messageText = String(localized: "Merged, but some files couldn't be deleted")
                    alert.informativeText = kept.joined(separator: "\n")
                    alert.runModal()
                }
                done()
            } catch {
                self.error = error.localizedDescription
            }
        }
    }

    static func warnings(_ merged: [MergedConfig], into name: String) -> [String] {
        func names(_ matches: (MergedConfig) -> Bool) -> String? {
            let found = merged.filter(matches).compactMap { ConfigName($0.name)?.display }
            return found.isEmpty ? nil : found.formatted(.list(type: .and))
        }
        var warnings: [String] = []
        if let exposed = names(\.plaintext) {
            warnings.append(String(localized: "\(exposed)'s content will be saved in \(name) unencrypted."))
        }
        if let direct = names(\.proxy) {
            warnings.append(String(localized: "\(direct) uses a proxy that \(name) doesn't. The proxy is not transferred."))
        }
        return warnings
    }
}
