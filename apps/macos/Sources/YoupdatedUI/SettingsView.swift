import AppKit
import SwiftUI
import YoupdatedKit

public struct SettingsView: View {
    public enum Pane: Hashable, Sendable { case general, view, notifications, privacy, configs, advanced, about }

    public static let size = CGSize(width: 480, height: 450)

    @State private var navigation: SettingsNavigation
    @Environment(AppModel.self) private var model
    @Environment(ConfigsModel.self) private var configs: ConfigsModel?
    @Environment(ConfigWindows.self) private var windows: ConfigWindows?

    public init(pane: Pane = .general) {
        _navigation = State(initialValue: SettingsNavigation(pane: pane))
    }

    public var body: some View {
        let chosen = navigation.model(configs, fallback: model)
        TabView(selection: $navigation.pane) {
            Tab(String(localized: "General"), systemImage: "gearshape", value: .general) {
                GeneralSettings().environment(chosen)
            }
            Tab(String(localized: "View"), systemImage: "rectangle.grid.1x2", value: .view) {
                ViewSettings().environment(chosen)
            }
            Tab(String(localized: "Notifications"), systemImage: "bell.badge", value: .notifications) {
                NotificationSettings().id(chosen.id).environment(chosen)
            }
            Tab(String(localized: "Privacy"), systemImage: "hand.raised", value: .privacy) {
                PrivacySettings().id(chosen.id).environment(chosen)
            }
            if configs?.isOn == true {
                Tab(String(localized: "Configs"), systemImage: "square.stack", value: .configs) { ConfigsSettings() }
            }
            Tab(String(localized: "Advanced"), systemImage: "gearshape.2", value: .advanced) { AdvancedSettings() }
            Tab(String(localized: "About"), systemImage: "info.circle", value: .about) { AboutSettings() }
        }
        .environment(navigation)
        .onAppear { windows?.settings = navigation }
        .pointingButtons()
        .frame(minWidth: Self.size.width, maxWidth: .infinity, minHeight: 320, maxHeight: .infinity)
        .background { ResizableWindow() }
        .background { PointingToolbar() }
        .onChange(of: configs?.isOn) {
            if configs?.isOn != true {
                navigation.config = nil
                if navigation.pane == .configs { navigation.pane = .advanced }
            }
        }
    }
}

private struct ResizableWindow: NSViewRepresentable {
    func makeNSView(context: Context) -> NSView { Bridge() }
    func updateNSView(_ view: NSView, context: Context) {}

    private final class Bridge: NSView {
        private var observer: NSKeyValueObservation?

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            observer = window?.observe(\.styleMask, options: .initial) { window, _ in
                MainActor.assumeIsolated {
                    if !window.styleMask.contains(.resizable) { window.styleMask.insert(.resizable) }
                }
            }
        }
    }
}

struct GeneralSettings: View {
    @Environment(AppModel.self) private var model
    @Environment(ConfigsModel.self) private var configs: ConfigsModel?
    @Environment(LoginItem.self) private var loginItem

    var body: some View {
        Form {
            ConfigPart {
                if configs?.isOn == true { Section { schedule } } else { schedule }
            }
            AllConfigsPart {
                if configs?.isOn == true { Section { app } } else { app }
            }
        }
        .formStyle(.grouped)
        .measuresParts()
        .toggleStyle(.pointingSwitch)
        .onAppear { loginItem.refresh() }
    }

    @ViewBuilder private var app: some View {
        Picker(String(localized: "Show Youpdated in"), selection: Bindable(model).presence) {
            ForEach(AppPresence.allCases, id: \.self) { Text($0.title).tag($0) }
        }
        .help(String(localized: "In the Dock, Youpdated works like other apps"))

        Toggle(String(localized: "Start at login"), isOn: Binding(get: { loginItem.enabled }, set: { loginItem.set($0) }))
        if loginItem.needsApproval {
            Button(String(localized: "Allow in Login Items…")) { loginItem.openSystemSettings() }
        }
        if let error = loginItem.error {
            Text(error).font(.caption).foregroundStyle(.red)
        }
    }

    @ViewBuilder private var schedule: some View {
        Picker(String(localized: "Check for updates"), selection: Binding(
            get: { model.settings.checkIntervalHours },
            set: { hours in Task { await model.update(SettingsPatch(checkIntervalHours: hours)) } }
        )) {
            ForEach(Settings.intervals, id: \.self) { hours in
                Text(hours == 1 ? String(localized: "Every hour") : String(localized: "Every \(hours) hours")).tag(hours)
            }
        }
        .disabled(!canChange)
        if !canChange {
            LabeledContent(String(localized: "Next check"), value: model.isRunning
                           ? String(localized: "When it's unlocked") : String(localized: "When it's opened"))
        } else if model.connection == .offline && model.nextCheck != nil {
            LabeledContent(String(localized: "Next check"), value: String(localized: "When you're back online"))
        } else if let next = model.nextCheck {
            LabeledContent(String(localized: "Next check"),
                           value: next <= model.currentDate ? String(localized: "Now") : next.formatted(date: .omitted, time: .shortened))
        } else {
            LabeledContent(String(localized: "Next check"), value: String(localized: "Paused"))
        }
    }

    private var canChange: Bool { model.isRunning && !model.isLocked }
}

public struct SettingsPaneView: View {
    let pane: SettingsView.Pane

    public init(_ pane: SettingsView.Pane) {
        self.pane = pane
    }

    public var body: some View {
        Group {
            switch pane {
            case .general: GeneralSettings()
            case .view: ViewSettings()
            case .notifications: NotificationSettings()
            case .privacy: PrivacySettings()
            case .configs: ConfigsSettings()
            case .advanced: AdvancedSettings()
            case .about: AboutSettings()
            }
        }
        .pointingButtons()
    }
}

/// Settings → View (display preferences, Show icons, and App Icons)
struct ViewSettings: View {
    @Environment(AppModel.self) private var model
    @Environment(ConfigsModel.self) private var configs: ConfigsModel?
    @Environment(ConfigWindows.self) private var windows: ConfigWindows?
    @State private var showsMoreIcons = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        Form {
            if configs?.isOn == true {
                ConfigPart {
                    icons
                    addButtons
                }
                AllConfigsPart {
                    Section { feed }
                    combined
                    contributors
                }
            } else {
                feed
                icons
                addButtons
            }
            AppIconSections()
        }
        .formStyle(.grouped)
        .measuresParts()
        .toggleStyle(.pointingSwitch)
    }

    @ViewBuilder private var feed: some View {
        @Bindable var model = model
        Picker(String(localized: "Density"), selection: $model.viewOptions.density) {
            ForEach(ViewOptions.Density.allCases, id: \.self) { Text($0.title).tag($0) }
        }
        Picker(String(localized: "Group by"), selection: $model.viewOptions.grouping) {
            ForEach(ViewOptions.Grouping.allCases, id: \.self) { Text($0.title).tag($0) }
        }
        Toggle(String(localized: "Group read updates"), isOn: $model.viewOptions.groupsReadUpdates)
            .disabled(model.viewOptions.grouping == .day)
            .help(String(localized: "Read updates organized by group instead of Earlier"))
        Picker(String(localized: "Low priority"), selection: $model.viewOptions.showsLowPriority) {
            Text(String(localized: "Show in the Feed")).tag(true)
            Text(String(localized: "Hide from the Feed")).tag(false)
        }
        Picker(String(localized: "Read updates"), selection: $model.viewOptions.readUpdates) {
            ForEach(ViewOptions.ReadUpdates.allCases, id: \.self) { Text($0.title).tag($0) }
        }
        Toggle(String(localized: "Previews"), isOn: $model.viewOptions.previews)
        Picker(String(localized: "Times"), selection: $model.viewOptions.times) {
            ForEach(ViewOptions.Times.allCases, id: \.self) { Text($0.title).tag($0) }
        }
    }

    private var combined: some View {
        Section {
            Picker(String(localized: "Config tabs show"), selection: Bindable(model.preferences).tabDetail) {
                ForEach(TabDetail.allCases, id: \.self) { Text($0.title).tag($0) }
            }
            Toggle(String(localized: "Show Combined"), isOn: Binding(
                get: { model.preferences.showsCombined }, set: { windows?.showCombined($0, model.preferences) }
            ))
            .help(String(localized: "Updates and Following from all unlocked configs"))
        }
    }

    @ViewBuilder private var contributors: some View {
        if let configs {
            Section {
                Toggle(String(localized: "Fetch contributors' profile pictures"), isOn: Binding(
                    get: { configs.fetchesContributorPictures },
                    set: { on in Task { await configs.setFetchesContributorPictures(on) } }
                ))
                .disabled(!configs.addable.contains { $0 === configs.primary }
                          || configs.primary.hello?.ops.contains("avatar.get") != true)
            } footer: {
                Text(String(localized: "Fetches from GitHub once a month, through your default config's proxy settings."))
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .multilineTextAlignment(.trailing)
            }
        }
    }

    private var icons: some View {
        Section {
            Toggle(isOn: Binding(
                get: { model.settings.showIcons },
                set: { on in
                    let pictures = configs?.isOn == true ? model.settings.contributorIcons : nil
                    Task { await model.update(SettingsPatch(showIcons: on, contributorIcons: pictures)) }
                }
            )) {
                HStack(spacing: 6) {
                    if configs?.isOn != true {
                        Button {
                            withAnimation(Motion.expand(reduceMotion)) { showsMoreIcons.toggle() }
                        } label: {
                            Image(systemName: "chevron.right")
                                .font(.caption.weight(.semibold))
                                .foregroundStyle(.secondary)
                                .rotationEffect(.degrees(showsMoreIcons ? 90 : 0))
                                .frame(width: 12, height: 16)
                                .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .clickable()
                        .accessibilityLabel(showsMoreIcons ? String(localized: "Hide More") : String(localized: "Show More"))
                    }
                    Text(String(localized: "Show icons"))
                }
            }
            .disabled(!model.icons.isAvailable)
            if showsMoreIcons && configs?.isOn != true {
                Toggle(String(localized: "Fetch contributors' profile pictures"), isOn: Binding(
                    get: { model.settings.contributorIcons },
                    set: { on in Task { await model.update(SettingsPatch(contributorIcons: on)) } }
                ))
                .disabled(!model.settings.showIcons || model.hello?.ops.contains("avatar.get") != true)
                .help(String(localized: "From GitHub once a month"))
                .padding(.leading, 18)
            }
        } footer: {
            Text(String(localized: "Fetched through your proxy settings"))
                .font(.caption)
                .foregroundStyle(.secondary)
        }
    }

    private var addButtons: some View {
        Section {
            Toggle(String(localized: "Show Add to Youpdated buttons"), isOn: Binding(
                get: { model.settings.addButtons == true },
                set: { on in Task { await model.update(SettingsPatch(addButtons: on)) } }
            ))
            .disabled(model.settings.addButtons == nil)
        } footer: {
            Text(String(localized: "Look for and display Add to Youpdated links in updates' notes."))
                .font(.caption)
                .foregroundStyle(.secondary)
        }
    }
}

struct NotificationSettings: View {
    @Environment(AppModel.self) private var model
    @Environment(ConfigsModel.self) private var configs: ConfigsModel?
    @Environment(NotificationPermission.self) private var permission

    var body: some View {
        Form {
            if configs?.isOn == true {
                ConfigPart(note: String(localized: "The command line uses its webhooks and command too.")) {
                    Section { options }
                    NotifySections()
                }
                AllConfigsPart {
                    priorities
                    systemSettings
                }
            } else {
                options
                priorities
                systemSettings
                NotifySections()
            }
        }
        .formStyle(.grouped)
        .measuresParts()
        .toggleStyle(.pointingSwitch)
        // Again once its config is open and unlocked
        .task(id: model.isRunning && !model.isLocked) { await model.loadNotify() }
        .task { await permission.refresh() }
        // catches a change made in System Settings while this pane is open
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            Task { await permission.refresh() }
        }
    }

    @ViewBuilder private var options: some View {
        // off whenever macOS won't show them
        Toggle(String(localized: "Show notifications"), isOn: Binding(
            get: { model.settings.osNotifications && !permission.denied },
            set: { on in
                Task {
                    if on { await permission.request() }
                    await model.update(SettingsPatch(osNotifications: on))
                }
            }
        ))
        .disabled(permission.denied)
        if permission.denied {
            Text(String(localized: "Notifications for Youpdated are turned off in System Settings."))
                .font(.caption)
                .foregroundStyle(.secondary)
            Button(String(localized: "Allow in Notification Settings…")) { permission.openSystemSettings() }
        }
        Toggle(String(localized: "Send a daily digest"), isOn: Binding(
            get: { model.settings.digestTime != nil },
            set: { on in Task { await model.update(SettingsPatch(digestTime: .some(on ? DigestSchedule.suggested : nil))) } }
        ))
        if let time = model.settings.digestTime {
            DatePicker(String(localized: "Digest time"), selection: Binding(
                get: { Self.date(for: time) },
                set: { date in
                    let parts = Calendar.current.dateComponents([.hour, .minute], from: date)
                    let time = DigestSchedule.time(hour: parts.hour ?? 18, minute: parts.minute ?? 0)
                    Task { await model.update(SettingsPatch(digestTime: .some(time))) }
                }
            ), displayedComponents: .hourAndMinute)
        }
    }

    private var priorities: some View {
        Section {
            ForEach(Priority.allCases, id: \.self) { priority in
                LabeledContent {
                    Text(PriorityStyle.label(priority)).foregroundStyle(.secondary)
                } label: {
                    HStack(spacing: 6) {
                        // fixed col b/c bells vary in size
                        Image(systemName: PriorityStyle.symbolName(priority)).frame(width: 24)
                        Text(Wording.priority(priority))
                    }
                }
            }
        } header: {
            FirstSectionTitle(text: String(localized: "Priorities"))
        }
    }

    @ViewBuilder private var systemSettings: some View {
        if !permission.denied {
            Button(String(localized: "Notification Settings…")) { permission.openSystemSettings() }
        }
    }

    static func date(for time: String) -> Date {
        let parts = DigestSchedule.components(time) ?? DateComponents(hour: 18, minute: 0)
        return Calendar.current.date(bySettingHour: parts.hour ?? 18, minute: parts.minute ?? 0, second: 0, of: Date()) ?? Date()
    }
}

/// Settings → Privacy. Editable config settings: proxy and fast mode
struct PrivacySettings: View {
    @Environment(AppModel.self) private var model
    @Environment(ConfigsModel.self) private var configs: ConfigsModel?
    @State private var choice: ProxyChoice = .none
    @State private var address = ""
    @State private var saving = false
    @State private var error: String?
    @State private var confirmsFastMode = false
    /// A change waiting on `user_agent: youpdated` being confirmed
    @State private var unconfirmed: Change?

    enum ProxyChoice: Hashable { case none, tor, torBrowser, custom }

    struct Change {
        var proxy: String??
        var fastMode: Bool?
    }

    /// The Tor service's and Tor Browser's SOCKS ports
    static let tor = "socks5://127.0.0.1:9050"
    static let torBrowser = "socks5://127.0.0.1:9150"

    var body: some View {
        Form {
            ConfigPart(note: String(localized: "The command line uses these too.")) { options }
            if let configs, configs.isOn, configs.models.contains(where: { $0.offersLock || configs.isEncrypted($0) }) {
                AllConfigsPart { AutoLockSection() }
            } else if configs?.isOn == true {
                ConfigPartEnd()
            }
        }
        .formStyle(.grouped)
        .measuresParts()
        .toggleStyle(.pointingSwitch)
        // Again once its config is open and unlocked
        .task(id: model.isRunning && !model.isLocked) {
            await model.loadPrivacy()
            sync()
        }
        .onChange(of: model.privacy) { sync() }
        .confirmationDialog(String(localized: "Turn on fast mode?"), isPresented: $confirmsFastMode) {
            Button(String(localized: "Turn On Fast Mode")) { save(fastMode: true) }
            Button(String(localized: "Cancel"), role: .cancel) {}
        } message: {
            Text(String(localized: "Requests may look automated. Sites are more likely to rate limit or block them, and they're easier to link to you, even through a proxy."))
        }
        .userAgentConfirmation(isPresented: Binding(
            get: { unconfirmed != nil },
            set: { shown in
                if !shown, unconfirmed != nil {
                    unconfirmed = nil
                    sync()
                }
            }
        )) {
            guard let change = unconfirmed else { return }
            unconfirmed = nil
            save(proxy: change.proxy, fastMode: change.fastMode, confirmUserAgent: true)
        }
    }

    @ViewBuilder private var options: some View {
        if model.canEncrypt || model.status?.encrypted.any == true {
            EncryptionSection()
            if model.offersLock && configs?.isOn != true {
                AutoLockSection()
            }
        } else if model.needsEncryptionExtra {
            Text(LocalizedStringKey(String(localized: "This engine can't encrypt without the `cryptography` package. Add it with `youpdated extras install encryption`.")))
                .foregroundStyle(.secondary)
        }
        if let privacy = model.privacy {
            proxySection(privacy)
            fastModeSection(privacy)
            configSection(privacy)
        } else if !model.canEditPrivacy {
            Text(LocalizedStringKey(String(localized: "This engine can't change privacy settings. Edit `settings.privacy` manually.")))
                .foregroundStyle(.secondary)
        } else if let problem = model.status?.configError {
            Label {
                Text(problem)
            } icon: {
                Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(.yellow)
            }
        } else {
            ProgressView().controlSize(.small).frame(maxWidth: .infinity)
        }
    }

    private func proxySection(_ privacy: Privacy) -> some View {
        Section {
            Picker(String(localized: "Proxy"), selection: Binding(get: { choice }, set: { choose($0) })) {
                Text(String(localized: "None")).tag(ProxyChoice.none)
                Text(String(localized: "Tor")).tag(ProxyChoice.tor)
                Text(String(localized: "Tor Browser")).tag(ProxyChoice.torBrowser)
                Text(String(localized: "Custom")).tag(ProxyChoice.custom)
            }
            .disabled(saving)
            if choice == .custom {
                LabeledContent(String(localized: "Address")) {
                    HStack {
                        TextField(String(localized: "Address"), text: $address, prompt: Text(verbatim: "socks5://127.0.0.1:1080"))
                            .labelsHidden()
                            .textFieldStyle(.roundedBorder)
                            .autocorrectionDisabled()
                            .onSubmit(apply)
                        Button(String(localized: "Use"), action: apply)
                            .disabled(saving || trimmed.isEmpty || trimmed == privacy.proxy)
                    }
                }
            }
            if saving {
                HStack(spacing: 6) {
                    ProgressView().controlSize(.small)
                    Text(String(localized: "Connecting to the proxy…")).foregroundStyle(.secondary)
                }
            }
            if let error {
                Text(error).font(.caption).foregroundStyle(.red).textSelection(.enabled)
            }
        } footer: {
            Text(String(localized: "Every request goes through this proxy. If it stops answering, checks stop."))
                .font(.caption)
                .foregroundStyle(.secondary)
        }
    }

    private func fastModeSection(_ privacy: Privacy) -> some View {
        Section {
            Toggle(String(localized: "Fast mode"), isOn: Binding(
                get: { privacy.fastMode },
                set: { on in if on { confirmsFastMode = true } else { save(fastMode: false) } }
            ))
            .disabled(saving)
        } footer: {
            Text(String(localized: "Shorter gaps between requests. Faster checks, but it is easier to identify traffic."))
                .font(.caption)
                .foregroundStyle(.secondary)
        }
    }

    /// `rotate` and `youpdated` are keywords
    static func userAgent(_ value: String) -> String {
        switch value {
        case "rotate": String(localized: "A new browser each check")
        case "youpdated": String(localized: "Youpdated identifies itself")
        default: value
        }
    }

    private func configSection(_ privacy: Privacy) -> some View {
        Section {
            LabeledContent(String(localized: "User agent"), value: Self.userAgent(privacy.userAgent))
            LabeledContent(String(localized: "Gap between requests to a site"), value: Self.seconds(privacy.jitter))
            LabeledContent(String(localized: "Requests at once"), value: privacy.concurrency.formatted())
            LabeledContent(String(localized: "Timeout"), value: Self.seconds([privacy.timeout]))
            if let path = model.status?.configPath {
                Button(String(localized: "Show Config in Finder")) {
                    NSWorkspace.shared.activateFileViewerSelecting([URL(filePath: path)])
                }
            }
        } header: {
            Text(String(localized: "Other Config settings"))
        } footer: {
            // markdown, for the code spans
            Text(LocalizedStringKey(model.status?.encrypted.config == true
                 ? String(localized: "Change these manually with `youpdated edit`.")
                 : String(localized: "Change these manually under `settings: privacy:`.")))
                .font(.caption)
                .foregroundStyle(.secondary)
        }
    }

    private var trimmed: String { address.trimmingCharacters(in: .whitespacesAndNewlines) }

    /// "0.5-3 s", "20 s"
    static func seconds(_ values: [Double]) -> String {
        let style = FloatingPointFormatStyle<Double>.number.precision(.fractionLength(0...2))
        let parts = (values.first == values.last ? Array(values.prefix(1)) : values).map { $0.formatted(style) }
        return String(localized: "\(parts.joined(separator: "-")) s")
    }

    private func sync() {
        guard let privacy = model.privacy, !saving else { return }
        switch privacy.proxy {
        case nil: choice = .none
        case Self.tor: choice = .tor
        case Self.torBrowser: choice = .torBrowser
        case let proxy?:
            choice = .custom
            address = proxy
        }
    }

    private func choose(_ new: ProxyChoice) {
        error = nil
        choice = new
        switch new {
        case .none: save(proxy: .some(nil))
        case .tor: save(proxy: Self.tor)
        case .torBrowser: save(proxy: Self.torBrowser)
        case .custom:
            if address.isEmpty || address == Self.tor || address == Self.torBrowser { address = "" }
        }
    }

    private func apply() {
        guard !trimmed.isEmpty, trimmed != model.privacy?.proxy else { return }
        save(proxy: trimmed)
    }

    private func save(proxy: String?? = nil, fastMode: Bool? = nil, confirmUserAgent: Bool = false) {
        error = nil
        saving = true
        Task {
            let outcome = await model.setPrivacy(proxy: proxy, fastMode: fastMode, confirmUserAgent: confirmUserAgent)
            saving = false
            switch outcome {
            case .saved:
                sync()
            case .needsUserAgentConfirmation:
                unconfirmed = Change(proxy: proxy, fastMode: fastMode)
            case .failed(let problem):
                error = problem
                // a custom address that failed stays
                if choice != .custom { sync() }
            }
        }
    }
}

/// Privacy's first section: encryption at rest, and if the key is remembered
struct EncryptionSection: View {
    @Environment(AppModel.self) private var model
    @State private var remembered = false
    @State private var sheet: EncryptionSheet.Mode?

    private var encrypted: Bool { model.status?.encrypted.any == true }

    var body: some View {
        Section {
            LabeledContent(String(localized: "Encryption"), value: encrypted ? String(localized: "On") : String(localized: "Off"))
            if encrypted && model.supportsKeys {
                Toggle(String(localized: "Remember on this computer"), isOn: Binding(
                    get: { remembered },
                    set: { on in
                        model.setRemembered(on)
                        remembered = model.remembersKey
                    }
                ))
                .help(String(localized: "Stores a key to unlock Youpdated in your keychain. Not the passphrase"))
            }
            if model.canEncrypt {
                HStack {
                    if encrypted {
                        Button(String(localized: "Change Passphrase…")) { sheet = .change }
                        Button(String(localized: "Turn Off Encryption…")) { sheet = .disable }
                    } else {
                        Button(String(localized: "Turn On Encryption…")) { sheet = .enable }
                    }
                }
            }
        } header: {
            FirstSectionTitle(text: String(localized: "Encryption"))
        } footer: {
            Text(LocalizedStringKey(encrypted
                 ? String(localized: "Your follows and history are encrypted with your passphrase. Changing it makes a new key, so keyfiles and keystore entries stop working.")
                 : String(localized: "Encrypt your follows and history with a passphrase, so they can't be read without it.")))
                .font(.caption)
                .foregroundStyle(.secondary)
        }
        .onAppear { remembered = Keychain.exists(.key(model.configName)) }
        .sheet(item: $sheet, onDismiss: { remembered = model.remembersKey }) { mode in
            EncryptionSheet(mode: mode)
        }
    }
}

/// Privacy: for an encrypted config to auto-lock
struct AutoLockSection: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        @Bindable var model = model
        Section {
            Toggle(String(localized: "Lock when the screen locks"), isOn: $model.autoLock.onScreenLock)
            Picker(String(localized: "Lock when unused for"), selection: $model.autoLock.idleMinutes) {
                ForEach(choices, id: \.self) { Text(AutoLock.label(minutes: $0)).tag($0) }
            }
        } header: {
            FirstSectionTitle(text: String(localized: "Lock Automatically"))
        } footer: {
            Text(String(localized: "Youpdated doesn't check for updates until it's unlocked."))
                .font(.caption)
                .foregroundStyle(.secondary)
        }
    }

    private var choices: [Int] {
        let choices = AutoLock.idleChoices
        return choices.contains(model.autoLock.idleMinutes) ? choices : (choices + [model.autoLock.idleMinutes]).sorted()
    }
}

/// Asks for the passphrases to turn encryption on, change, or turn it off
struct EncryptionSheet: View {
    enum Mode: String, Identifiable { case enable, change, disable; var id: String { rawValue } }

    let mode: Mode
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @State private var current = ""
    @State private var new = ""
    @State private var confirm = ""
    @State private var remember = true
    @State private var working = false
    @State private var error: String?
    @State private var mismatchShown = false

    private var asksCurrent: Bool { mode != .enable }
    private var asksNew: Bool { mode != .disable }

    private var ready: Bool {
        (!asksCurrent || !current.isEmpty) && (!asksNew || (!new.isEmpty && new == confirm)) && !working
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(title).font(.headline)
            Text(message).fixedSize(horizontal: false, vertical: true)
            Form {
                if asksCurrent {
                    SecureField(mode == .change ? String(localized: "Current passphrase") : String(localized: "Passphrase"), text: $current,
                                prompt: Text(String(localized: "Enter your passphrase")))
                }
                if asksNew {
                    SecureField(String(localized: "New passphrase"), text: $new, prompt: Text(String(localized: "Enter a passphrase")))
                    SecureField(String(localized: "Confirm passphrase"), text: $confirm, prompt: Text(String(localized: "Enter it again")))
                }
                if mode == .enable && model.supportsKeys {
                    Toggle(String(localized: "Remember on this computer"), isOn: $remember)
                }
            }
            .formStyle(.columns)
            .toggleStyle(.pointingCheckbox)
            if mismatchShown {
                Text(String(localized: "The passphrases don't match.")).font(.caption).foregroundStyle(.red)
            } else if let error {
                Text(error).font(.caption).foregroundStyle(.red)
            }
            HStack {
                if working {
                    ProgressView().controlSize(.small)
                }
                Spacer()
                Button(String(localized: "Cancel"), role: .cancel) { dismiss() }
                    .keyboardShortcut(.cancelAction)
                Button(action: run) { Text(action) }
                    .keyboardShortcut(.defaultAction)
                    .disabled(!ready)
            }
        }
        .padding(20)
        .frame(width: 420)
        .interactiveDismissDisabled(working)
        .task(id: [new, confirm]) {
            mismatchShown = false
            guard asksNew && !confirm.isEmpty && new != confirm else { return }
            try? await Task.sleep(for: .seconds(1))
            if !Task.isCancelled {
                mismatchShown = true
            }
        }
    }

    private var title: String {
        switch mode {
        case .enable: String(localized: "Turn on encryption?")
        case .change: String(localized: "Change the passphrase?")
        case .disable: String(localized: "Turn off encryption?")
        }
    }

    private var message: String {
        switch mode {
        case .enable: String(localized: "Your follows and history will need the passphrase to open. There is no recovery if you forget it.")
        case .change: String(localized: "This also makes a new key. There is no recovery if you forget the new passphrase.")
        case .disable: String(localized: "Your follows and history are written back as plain files.")
        }
    }

    private var action: String {
        switch mode {
        case .enable: String(localized: "Encrypt")
        case .change: String(localized: "Change Passphrase")
        case .disable: String(localized: "Turn Off")
        }
    }

    private func run() {
        working = true
        error = nil
        Task {
            let outcome = switch mode {
            case .enable: await model.encrypt(passphrase: new, remember: remember)
            case .change: await model.changePassphrase(current: current, new: new)
            case .disable: await model.decrypt(passphrase: current)
            }
            working = false
            switch outcome {
            case .done:
                dismiss()
            case .wrongPassphrase:
                current = ""
                error = String(localized: "That passphrase didn't unlock Youpdated.")
            case .failed(let problem):
                error = problem
            }
        }
    }
}

/// Settings → Advanced
struct AdvancedSettings: View {
    @Environment(AppModel.self) private var model
    @Environment(Removal.self) private var removal
    @State private var logging = AppLog.shared.enabled
    @State private var logExists = AppLog.shared.exists
    @State private var confirmingRemoval = false

    var body: some View {
        @Bindable var model = model
        Form {
            MultipleConfigsSection()
            Section {
                Toggle(String(localized: "Hide suggestions to watch Youpdated"), isOn: $model.hidesSelfWatchSuggestions)
            } footer: {
                Text(String(localized: "No prompts to add Youpdated to your sources."))
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            Section {
                Toggle(String(localized: "Save diagnostic logs"), isOn: Binding(
                    get: { logging },
                    set: { on in
                        AppLog.shared.enabled = on
                        logging = on
                        if on {
                            let os = ProcessInfo.processInfo.operatingSystemVersionString
                            AppLog.shared.write("Diagnostic logs enabled, Youpdated \(model.appVersion), engine \(model.engineVersion ?? "not running"), macOS \(os)")
                        }
                        logExists = AppLog.shared.exists
                    }
                ))
                Button(String(localized: "Show Log in Finder")) {
                    NSWorkspace.shared.activateFileViewerSelecting([AppLog.shared.file])
                }
                .disabled(!logExists)
            } footer: {
                Text(String(localized: "Saves errors to ~/Library/Logs/Youpdated/app.log for bug reports."))
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            Section {
                LabeledContent {
                    Button(String(localized: "Remove…")) { confirmingRemoval = true }
                } label: {
                    Text(String(localized: "Remove Youpdated from this Mac"))
                    Text(String(localized: "Turns off Start at login, clears notifications, the saved key, and app settings."))
                }
            }
        }
        .formStyle(.grouped)
        .toggleStyle(.pointingSwitch)
        .onAppear { logExists = AppLog.shared.exists }
        .sheet(isPresented: $confirmingRemoval) { RemoveFromMacSheet() }
        .alert(
            String(localized: "Youpdated has been removed"),
            isPresented: Binding(
                get: { if case .removed = removal.state { !removal.quitting } else { false } },
                set: { _ in })
        ) {
            if removal.canTrashApp {
                Button(String(localized: "Move to Trash and Quit")) { removal.quit(trash: true) }
                    .keyboardShortcut(.defaultAction)
            }
            Button(String(localized: "Quit")) { removal.quit(trash: false) }
        } message: {
            Text(removedMessage)
        }
    }

    private var removedMessage: String {
        guard case .removed(let dataRemoved) = removal.state else { return "" }
        switch dataRemoved {
        case true: return String(localized: "Your config and history are removed.")
        case false: return String(localized: "Some of your config and history couldn't be deleted. Run youpdated uninstall in Terminal.")
        case nil: return String(localized: "Your config and history were kept.")
        }
    }
}

/// Asks before Remove Youpdated from this Mac
struct RemoveFromMacSheet: View {
    @Environment(AppModel.self) private var model
    @Environment(ConfigsModel.self) private var configs: ConfigsModel?
    @Environment(Removal.self) private var removal
    @Environment(\.dismiss) private var dismiss
    @State private var alsoData = false

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(String(localized: "Remove Youpdated from this Mac?"))
                .font(.headline)
            Text(String(localized: "This turns off Start at login, clears notifications, the saved key, app settings, caches, and logs."))
                .fixedSize(horizontal: false, vertical: true)
            Toggle(configs?.isOn == true
                   ? String(localized: "Also delete all my configs and their history")
                   : String(localized: "Also delete my config and history"), isOn: $alsoData)
                .toggleStyle(.pointingCheckbox)
                .disabled(!removal.canRemoveData)
            if !removal.canRemoveData {
                Text(String(localized: "This development build uses its own config and history, existing ones are kept."))
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            HStack {
                if removal.state == .removing {
                    ProgressView().controlSize(.small)
                }
                Spacer()
                Button(String(localized: "Cancel"), role: .cancel) { dismiss() }
                    .keyboardShortcut(.cancelAction)
                Button(String(localized: "Remove"), role: .destructive) {
                    Task {
                        await removal.remove(alsoData: alsoData && removal.canRemoveData) {
                            if let configs { await configs.quit() } else { await model.quit() }
                        }
                        dismiss()
                    }
                }
                .disabled(removal.state != .idle)
            }
        }
        .padding(20)
        .frame(width: 400)
        .interactiveDismissDisabled(removal.state == .removing)
    }
}

struct AboutSettings: View {
    @Environment(AppModel.self) private var model
    @Environment(ConfigsModel.self) private var configs: ConfigsModel?
    @Environment(Updater.self) private var updater
    @Environment(\.openWindow) private var openWindow

    var body: some View {
        Form {
            HStack(spacing: 14) {
                Image(nsImage: NSApp.applicationIconImage).resizable().frame(width: 56, height: 56)
                VStack(alignment: .leading) {
                    Text(String(localized: "Youpdated")).font(.title2).bold()
                    Text(String(localized: "A simple update tracker for games, apps, packages and more.")).foregroundStyle(.secondary)
                }
            }
            LabeledContent(String(localized: "App version"), value: model.appVersion)
            LabeledContent(String(localized: "Engine version"), value: model.engineVersion ?? String(localized: "Not running"))
            Section(String(localized: "Updates")) {
                // Any config that watches Youpdated will do
                let watching = (configs?.models ?? [model]).contains { $0.watchesSelf == true }
                if let found = configs?.appUpdate ?? model.appUpdate.map({ ($0, model) }) {
                    LabeledContent(Wording.appUpdate(found.0.version)) { UpdateButton(update: found.0) }.environment(found.1)
                } else if watching {
                    Label(String(localized: "Youpdated is up to date"), systemImage: "checkmark.circle")
                } else if model.hidesSelfWatchSuggestions {
                    Text(String(localized: "Not watching for new versions"))
                } else {
                    LabeledContent(String(localized: "Not watching for new versions")) {
                        Button(SelfWatchOffer.title(model, shown: nil, configs)) { Task { await model.watchSelf() } }
                            .disabled(model.watchesSelf == nil)
                    }
                }
            }
            Section {
                HStack {
                    Button(String(localized: "Show Welcome…")) {
                        openWindow(id: WindowID.welcome)
                        NSApp.activate()
                    }
                    Spacer()
                    Button(String(localized: "Release Notes for \(model.appVersion)…")) {
                        updater.showWhatsNew(model: model)
                        openWindow(id: WindowID.whatsNew)
                        NSApp.activate()
                    }
                    .disabled(!model.inbox.loaded)
                }
                HStack {
                    Link(String(localized: "Documentation"), destination: Links.docs)
                        .buttonStyle(.hoverLink)
                    Spacer()
                    Link(destination: Links.repository) {
                        GitHubLabel(title: String(localized: "Youpdated on GitHub"))
                    }
                    .buttonStyle(.hoverLink)
                }
                if let path = model.status?.configPath {
                    let shown = (path as NSString).abbreviatingWithTildeInPath
                    LabeledContent(String(localized: "Config")) {
                        Button {
                            NSWorkspace.shared.activateFileViewerSelecting([URL(filePath: path)])
                        } label: {
                            Text(verbatim: shown)
                                .lineLimit(1)
                                .truncationMode(.middle)
                        }
                        .buttonStyle(.hoverLink)
                    }
                    .help(shown)
                }
            }
            Section(String(localized: "Made by")) {
                ContributorList()
                StarCard()
            }
        }
        .formStyle(.grouped)
        .toggleStyle(.pointingSwitch)
    }
}
