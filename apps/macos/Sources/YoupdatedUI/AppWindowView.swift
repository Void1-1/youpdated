import AppKit
import SwiftUI
import UniformTypeIdentifiers
import YoupdatedKit

/// The window feed of changes, followed items: one config's, or every unlocked one's in the combined view
public struct AppWindowView: View {
    @Environment(AppModel.self) private var model
    @Environment(WindowState.self) private var window
    @Environment(ConfigsModel.self) private var configs: ConfigsModel?
    @Environment(\.combined) private var combined
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @FocusState private var filterFocused: Bool

    public init() {}

    public var body: some View {
        // The toolbar stays while the window goes from one tab to another
        content
            .id(combined == nil ? model.id : nil)
            .pointingButtons()
            // Also while locked, when `TypeToFilter` disables it: without it the toolbar's other items would move
            .searchable(text: Binding(
                get: { model.feed.filter }, set: { text in for model in shown { model.feed.filter = text } }
            ), placement: .toolbar, prompt: String(localized: "Filter"))
            .searchFocused($filterFocused)
            .frame(minWidth: 460, minHeight: 480)
            .safeAreaInset(edge: .top, spacing: 0) { bars }
            .toolbar { toolbar }
            .toolbar(removing: .title)
            .onChange(of: window.focusesFilter) { _, focuses in
                guard focuses else { return }
                filterFocused = true
                window.focusesFilter = false
            }
            .background {
                // Any config's sheet can open from the combined view
                ForEach(combined == nil ? [model] : configs?.models ?? [model]) { config in
                    ConfigHost(front: model).environment(config)
                }
            }
            .background { TypeToFilter(enabled: !locked) }
            .dropDestination(for: URL.self) { urls, _ in dropped(urls) }
            .onChange(of: shown.map(\.id), initial: true) { for model in shown { model.feed.settle() } }
            .animation(Motion.fade, value: checking)
    }

    @ViewBuilder private var content: some View {
        if let combined {
            if combined.isEmpty {
                ContentUnavailableView(
                    String(localized: "All your configs are locked"), systemImage: "lock.fill",
                    description: Text(String(localized: "Unlock one to see its updates here.")))
            } else if !combined.contains(where: \.inbox.loaded) {
                loading
            } else {
                switch window.mode {
                case .updates: FeedView()
                case .following: FollowingView()
                }
            }
        } else if model.needsPassphrase || model.status?.locked == true {
            LockedView()
        } else if case .failed(let message) = model.engineState {
            ContentUnavailableView {
                Label(String(localized: "Youpdated can't check"), systemImage: "xmark.octagon")
            } description: {
                Text(message)
            }
        } else if model.engineState == .starting || !model.inbox.loaded {
            loading
        } else {
            switch window.mode {
            case .updates:
                if model.isEmptySetup && model.inbox.items.allSatisfy(\.starred) {
                    FirstLaunchView()
                } else {
                    FeedView()
                }
            case .following:
                FollowingView()
            }
        }
    }

    private var loading: some View {
        ProgressView()
            .controlSize(.small)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    @ViewBuilder private var bars: some View {
        VStack(spacing: 0) {
            if configs?.isOn != true { Divider() }
            if checking {
                ProgressLine(fraction: progress)
                    .transition(.opacity)
            }
            if combined != nil, let configs {
                LockedConfigsBar(locked: configs.locked)
            }
            ForEach(shown) { ConfigBars().environment($0) }
        }
    }

    private var shown: [AppModel] { combined ?? [model] }
    private var locked: Bool { combined?.isEmpty ?? model.isLocked }
    private var checking: Bool { shown.contains(where: \.isChecking) }

    private var progress: Double {
        let all = shown.filter(\.isChecking).compactMap(\.progress)
        let of = all.reduce(0) { $0 + $1.of }
        return of > 0 ? Double(all.reduce(0) { $0 + $1.done }) / Double(of) : 0
    }

    @ToolbarContentBuilder private var toolbar: some ToolbarContent {
        ToolbarItem(placement: .navigation) {
            @Bindable var window = window
            Picker(String(localized: "View"), selection: $window.mode) {
                Text(String(localized: "Updates")).tag(WindowState.Mode.updates)
                Text(String(localized: "Following")).tag(WindowState.Mode.following)
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            .fixedSize()
            .clickable()
            .disabled(locked)
        }
        ToolbarItemGroup(placement: .primaryAction) {
            Button {
                for model in shown { Task { await model.checkNow() } }
            } label: {
                Label(String(localized: "Check Now"), systemImage: "arrow.clockwise")
                    .symbolEffect(.rotate, options: .repeat(.continuous), isActive: checking && !reduceMotion)
            }
            .help(String(localized: "Check Now"))
            .clickable()
            .disabled(shown.allSatisfy { $0.engine == nil || $0.needsPassphrase || $0.isChecking })
            AddButton().disabled(locked)
            MoreMenu().disabled(locked)
            if shown.contains(where: \.hasProblems) {
                ProblemsButton()
            }
        }
    }

    /// A link is added; a package.json, requirements.txt, pyproject.toml, or Brewfile is imported
    private func dropped(_ urls: [URL]) -> Bool {
        guard let url = urls.first else { return false }
        if url.isFileURL {
            window.beginImport(url, model: model)
        } else {
            window.add(url.absoluteString, model: model)
        }
        return true
    }
}

/// A config's sheets, and what its window state changes elsewhere
private struct ConfigHost: View {
    let front: AppModel
    @Environment(AppModel.self) private var model
    @Environment(WindowState.self) private var frontWindow
    @Environment(ConfigsModel.self) private var configs: ConfigsModel?
    @Environment(ConfigWindows.self) private var windows: ConfigWindows?
    @Environment(\.combined) private var combined
    @Environment(\.combinedWindow) private var combinedWindow

    private var window: WindowState { model === front ? frontWindow : windows?.state(model, in: combinedWindow) ?? frontWindow }

    var body: some View {
        @Bindable var window = window
        Color.clear
            .frame(width: 0, height: 0)
            .sheet(isPresented: importing) { ImportSheet().modifier(sheet) }
            .sheet(isPresented: $window.showsNewConfig) { NewConfigSheet(draft: window.draft, from: model).modifier(sheet) }
            .sheet(item: $window.removing) { RemoveSheet(target: $0).modifier(sheet) }
            .sheet(item: $window.filtering) { FiltersSheet(target: $0).modifier(sheet) }
            .sheet(item: $window.settingInstalled) { InstalledSheet(target: $0).modifier(sheet) }
            .fileImporter(isPresented: $window.choosesImport, allowedContentTypes: [.json, .plainText, .data]) { result in
                if case .success(let url) = result { window.beginImport(url, model: model) }
            }
            .onChange(of: window.mode) { _, mode in
                model.feed.filter = ""
                guard combined != nil, let configs, let windows else { return }
                for other in configs.models where other !== model {
                    other.feed.filter = ""
                    windows.state(other, in: combinedWindow).mode = mode
                }
            }
            .onChange(of: window.showsAdd) { _, shows in
                guard shows, model !== front else { return }
                window.showsAdd = false
                frontWindow.addsTo = model.id
                frontWindow.showsAdd = true
            }
            .onChange(of: model.isLocked) { _, locked in
                guard locked else { return }
                model.feed.filter = ""
                window.showsAdd = false
                window.showsProblems = false
                window.choosesImport = false
                window.importFile = nil
                window.removing = nil
                window.filtering = nil
                window.settingInstalled = nil
                window.highlighted = nil
            }
    }

    private var sheet: SheetEnvironment { SheetEnvironment(model: model, window: window) }

    private struct SheetEnvironment: ViewModifier {
        let model: AppModel
        let window: WindowState

        func body(content: Content) -> some View {
            content.pointingButtons().environment(model).environment(window)
        }
    }

    private var importing: Binding<Bool> {
        Binding {
            window.importFile != nil && model.sources.importing != .idle
        } set: { shown in
            if !shown {
                window.importFile = nil
                model.sources.resetImport()
            }
        }
    }
}

/// Checks that wait for an answer, or that also run somewhere else
private struct ConfigBars: View {
    @Environment(AppModel.self) private var model
    @State private var confirmsUserAgent = false

    var body: some View {
        if model.needsUserAgentConfirmation {
            SlimBar(symbol: "hand.raised", text: String(localized: "Checks paused: confirm Youpdated may name itself in requests.")) {
                Link(String(localized: "Learn More"), destination: URL(string: "https://void1-1.github.io/youpdated/privacy/#user-agent")!)
                    .buttonStyle(.hoverLink)
                Button(String(localized: "Confirm…")) { confirmsUserAgent = true }
            }
            .userAgentConfirmation(isPresented: $confirmsUserAgent) {
                Task { await model.confirmUserAgent() }
            }
        }
        if model.showsCLINotice {
            SlimBar(symbol: "terminal", text: String(localized: "Checks are also running from the command line. Updates they find won't appear here.")) {
                Link(String(localized: "Learn More"), destination: URL(string: "https://void1-1.github.io/youpdated/usage/")!)
                    .buttonStyle(.hoverLink)
                Button(String(localized: "OK")) { Task { await model.dismissCLINotice() } }
            }
        }
    }
}

/// Typing in the window, outside a text field, goes to the filter
private struct TypeToFilter: NSViewRepresentable {
    let enabled: Bool

    func makeNSView(context: Context) -> Monitor { Monitor() }

    func updateNSView(_ view: Monitor, context: Context) {
        view.enabled = enabled
        view.updateSearch()
    }

    final class Monitor: NSView {
        var enabled = true
        private var monitor: Any?
        private var adds: NSObjectProtocol?

        private var search: NSSearchToolbarItem? {
            window?.toolbar?.items.lazy.compactMap { $0 as? NSSearchToolbarItem }.first
        }

        func updateSearch() {
            guard let search else { return }
            update(search)
        }

        private func update(_ search: NSSearchToolbarItem) {
            if search.preferredWidthForSearchField != 170 { search.preferredWidthForSearchField = 170 }
            if search.searchField.isEnabled != enabled { search.searchField.isEnabled = enabled }
        }

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            if let monitor { NSEvent.removeMonitor(monitor) }
            monitor = nil
            if let adds { NotificationCenter.default.removeObserver(adds) }
            adds = nil
            guard window != nil else { return }
            // build the toolbar after the view joins the window
            DispatchQueue.main.async { [weak self] in self?.updateSearch() }
            adds = NotificationCenter.default.addObserver(
                forName: NSToolbar.willAddItemNotification, object: nil, queue: .main
            ) { [weak self] note in
                let toolbar = note.object as? NSToolbar
                let item = note.userInfo?["item"] as? NSToolbarItem
                MainActor.assumeIsolated {
                    guard let self, toolbar != nil, toolbar === self.window?.toolbar,
                          let search = item as? NSSearchToolbarItem
                    else { return }
                    self.update(search)
                }
            }
            monitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
                MainActor.assumeIsolated { self?.redirect(event) }
                return event
            }
        }

        private func redirect(_ event: NSEvent) {
            guard enabled, let window, event.window === window,
                  event.modifierFlags.isDisjoint(with: [.command, .control, .option, .function]),
                  !(window.firstResponder is NSText),
                  let typed = event.characters, typed.count == 1, let scalar = typed.unicodeScalars.first,
                  !CharacterSet.whitespacesAndNewlines.union(.controlCharacters).contains(scalar),
                  let search
            else { return }
            updateSearch()
            search.beginSearchInteraction()
        }
    }
}

struct ProblemsButton: View {
    @Environment(AppModel.self) private var model
    @Environment(WindowState.self) private var window
    @Environment(\.combined) private var combined

    var body: some View {
        @Bindable var window = window
        let shown = (combined ?? [model]).filter(\.hasProblems)
        let count = shown.reduce(0) { $0 + $1.problemCount }
        Button {
            window.showsProblems.toggle()
        } label: {
            Label {
                Text(count, format: .number)
            } icon: {
                Image(systemName: "exclamationmark.triangle.fill")
            }
            .labelStyle(.titleAndIcon)
            .foregroundStyle(.orange)
            .accessibilityLabel(String(localized: "\(count) problems"))
        }
        .help(String(localized: "Problems"))
        .popover(isPresented: $window.showsProblems, arrowEdge: .bottom) {
            VStack(spacing: 0) {
                ForEach(shown) { ProblemsPopover().environment($0) }
            }
        }
    }
}

struct AddButton: View {
    @Environment(AppModel.self) private var model
    @Environment(WindowState.self) private var window

    var body: some View {
        @Bindable var window = window
        Button {
            window.showsAdd.toggle()
        } label: {
            Label(String(localized: "Add"), systemImage: "plus")
        }
        .help(String(localized: "Follow something new"))
        .clickable()
        .popover(isPresented: $window.showsAdd, arrowEdge: .bottom) {
            AddPanel()
                .onDisappear {
                    model.add.reset()
                    window.addsTo = nil
                }
        }
    }
}

/// Sort, Filter by source, Mark all read, Import a file
struct MoreMenu: View {
    @Environment(AppModel.self) private var model
    @Environment(WindowState.self) private var window
    @Environment(\.combined) private var combined

    var body: some View {
        let shown = combined ?? [model]
        @Bindable var model = model
        Menu {
            let byConfig = combined != nil && model.preferences.groupsCombinedByConfig
            Picker(String(localized: "Group By"), selection: Binding(
                get: { byConfig ? nil : model.viewOptions.grouping },
                set: { grouping in
                    if combined != nil { model.preferences.groupsCombinedByConfig = grouping == nil }
                    if let grouping { model.viewOptions.grouping = grouping }
                }
            )) {
                if combined != nil { Text(String(localized: "Config")).tag(ViewOptions.Grouping?.none) }
                ForEach(ViewOptions.Grouping.allCases, id: \.self) { Text($0.title).tag(ViewOptions.Grouping?.some($0)) }
            }
            Toggle(String(localized: "Group Read Updates"), isOn: $model.viewOptions.groupsReadUpdates)
                .disabled(model.viewOptions.grouping == .day && !byConfig)
            Picker(String(localized: "Density"), selection: $model.viewOptions.density) {
                ForEach(ViewOptions.Density.allCases, id: \.self) { Text($0.title).tag($0) }
            }
            Picker(String(localized: "Filter by Source"), selection: Binding(
                get: { model.inbox.sourceFilter }, set: { source in for model in shown { model.inbox.sourceFilter = source } }
            )) {
                Text(String(localized: "All Sources")).tag(String?.none)
                Divider()
                ForEach(Set(shown.flatMap(\.inbox.sources)).sorted(), id: \.self) { label in
                    Text(label).tag(String?.some(label))
                }
            }
            Divider()
            Button(String(localized: "Mark All as Read")) {
                for model in shown { Task { await model.feed.markAllRead() } }
            }
            .disabled(shown.allSatisfy { $0.unread == 0 })
            Button(String(localized: "Import a File…")) { window.choosesImport = true }
            Divider()
            SettingsLink { Text(String(localized: "Settings…")) }
        } label: {
            Label(String(localized: "More"), systemImage: "ellipsis")
        }
        .menuIndicator(.hidden)
        .help(String(localized: "More"))
        .clickable()
    }
}

public enum ImportInputs {
    public static func input(for url: URL) -> ImportInput {
        if ImportInput.format(forFileName: url.lastPathComponent) != nil {
            return .path(url.path)
        }
        let text = (try? String(contentsOf: url, encoding: .utf8)) ?? ""
        return .content(text, format: url.pathExtension.lowercased() == "json" ? "package.json" : "requirements.txt")
    }
}

public struct WindowCommands: Commands {
    let configs: ConfigsModel
    let windows: ConfigWindows

    public init(configs: ConfigsModel, windows: ConfigWindows) {
        self.configs = configs
        self.windows = windows
    }

    private var combined: Bool { configs.canCombine && windows.layout.front?.combined == true }
    private var model: AppModel { windows.layout.front.flatMap { windows.shown($0, configs) } ?? configs.active }
    private var shown: [AppModel] { combined ? configs.addable : [model] }
    private var locked: Bool { shown.allSatisfy(\.isLocked) }

    private func show(_ change: (WindowState) -> Void) {
        windows.showFront()
        change(windows.frontState(configs))
    }

    private var selected: CombinedFeed.Entry? { CombinedFeed(shown, byConfig: combined && model.preferences.groupsCombinedByConfig).selected }

    public var body: some Commands {
        CommandGroup(after: .appSettings) {
            if configs.isOn {
                if model.offersLock {
                    Button(String(localized: "Lock \(model.configName.display)")) { Task { await model.lock() } }
                        .disabled(!model.canLock)
                }
                if configs.models.contains(where: \.offersLock) {
                    Button(String(localized: "Lock All")) { Task { await configs.lockAll() } }
                        .keyboardShortcut("l", modifiers: [.command, .shift])
                        .disabled(!configs.canLock)
                }
            } else if model.offersLock {
                Button(String(localized: "Lock Youpdated")) { Task { await model.lock() } }
                    .keyboardShortcut("l", modifiers: [.command, .shift])
                    .disabled(!model.canLock)
            }
        }
        // Without New Window: each config has one
        CommandGroup(replacing: .newItem) {
            Button(String(localized: "Follow something new…")) { show { $0.add(model: model) } }
                .keyboardShortcut("n")
                .disabled(locked)
            Button(String(localized: "Import a file…")) { show { $0.choosesImport = true } }
                .disabled(locked)
            if configs.isOn {
                Button(String(localized: "New Config…")) { windows.newConfig() }
            }
        }
        CommandGroup(replacing: .saveItem) {
            Button(String(localized: "Close")) { windows.closeFront() }
                .keyboardShortcut("w")
            if configs.isOn {
                Button(String(localized: "Close Window")) { NSApp.keyWindow?.performClose(nil) }
                    .keyboardShortcut("w", modifiers: [.command, .shift])
            }
        }
        CommandGroup(before: .windowList) {
            if configs.isOn {
                let several = combined || (windows.layout.front?.tabs.count ?? 0) > 1
                Button(String(localized: "Show Previous Tab")) { windows.step(-1) }
                    .keyboardShortcut(.tab, modifiers: [.control, .shift])
                    .disabled(!several)
                Button(String(localized: "Show Next Tab")) { windows.step(1) }
                    .keyboardShortcut(.tab, modifiers: .control)
                    .disabled(!several)
            }
        }
        CommandGroup(after: .toolbar) {
            Button(String(localized: "Updates")) { show { $0.mode = .updates } }
                .keyboardShortcut("1")
            Button(String(localized: "Following")) { show { $0.mode = .following } }
                .keyboardShortcut("2")
            Button(String(localized: "Filter")) { show { $0.focusFilter() } }
                .keyboardShortcut("f")
                .disabled(locked)
            if configs.isOn {
                ConfigMenuItems(configs: configs, open: windows.choose, combined: combined) { windows.combine(nil) }
            } else {
                Divider()
            }
        }
        CommandMenu(String(localized: "Update")) {
            Button(String(localized: "Open link")) {
                if let entry = selected { Task { await entry.model.feed.open(entry.card) } }
            }
            .keyboardShortcut(.return, modifiers: .command)
            Button(String(localized: "Mark as Read or Unread")) {
                if let entry = selected { Task { await entry.model.feed.setRead(!entry.card.isUnread, entry.card) } }
            }
            .keyboardShortcut("u")
            Button(String(localized: "Mark all as Read")) { for model in shown { Task { await model.feed.markAllRead() } } }
                .keyboardShortcut("u", modifiers: [.command, .option])
            Divider()
            Button(String(localized: "Check now")) { for model in shown { Task { await model.checkNow() } } }
                .keyboardShortcut("r")
        }
    }
}

/// View → Configs
public struct ConfigMenuItems: View {
    let configs: ConfigsModel
    let open: (AppModel) -> Void
    let combined: Bool
    let combine: (() -> Void)?

    public init(
        configs: ConfigsModel, open: @escaping (AppModel) -> Void, combined: Bool = false, combine: (() -> Void)? = nil
    ) {
        self.configs = configs
        self.open = open
        self.combined = combined
        self.combine = combine
    }

    public var body: some View {
        Section(String(localized: "Configs")) {
            if configs.canCombine, let combine {
                Toggle(String(localized: "Combined"), isOn: Binding(get: { combined }, set: { _ in combine() }))
                    .keyboardShortcut("0", modifiers: .control)
            }
            ForEach(Array(configs.models.enumerated()), id: \.element.id) { index, model in
                Toggle(isOn: Binding(get: { configs.hasTab(model) }, set: { _ in open(model) })) {
                    if configs.isLocked(model) {
                        Label(model.configName.display, systemImage: "lock.fill")
                            .accessibilityLabel(String(localized: "\(model.configName.display), locked"))
                    } else {
                        Text(model.configName.display)
                    }
                }
                .keyboardShortcut(index < 9 ? KeyboardShortcut(KeyEquivalent(Character("\(index + 1)")), modifiers: .control) : nil)
            }
        }
    }
}
