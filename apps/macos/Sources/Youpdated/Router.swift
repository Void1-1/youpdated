import AppKit
import Observation
import SwiftUI
import YoupdatedKit
import YoupdatedUI

/// Opens windows from AppKit code: menu bar item, links, Services, notifications
@MainActor
final class Router {
    let windows = ConfigWindows()
    private let configs: ConfigsModel
    private var openWindow: OpenWindowAction?
    private var openSettings: OpenSettingsAction?
    private var waiting: [() -> Void] = []
    private var open: [TabLayout.Window.ID: WeakWindow] = [:]
    private(set) var isConnected = false
    var connected: (() -> Void)?

    private struct WeakWindow { weak var window: NSWindow? }

    init(configs: ConfigsModel) {
        self.configs = configs
        windows.open = { [weak self] in self?.open($0) }
        windows.close = { [weak self] in self?.closeTab($0) }
        windows.closeOthers = { [weak self] in self?.closeOthers($0) }
        windows.separate = { [weak self] in self?.separate($0) }
        windows.closeFront = { [weak self] in self?.closeFront() }
        windows.step = { [weak self] in self?.step($0) }
        windows.newConfig = { [weak self] in self?.newConfig() }
        windows.openBehind = { [weak self] in self?.openBehind($0) }
        windows.showFront = { [weak self] in self?.open() }
        windows.combine = { [weak self] in self?.combine($0) }
        windows.layoutChanged = { [weak self] in
            guard let self else { return }
            let combines = windows.layout.windows.contains(where: \.combined)
            Task { await configs.setCombines(combines) }
        }
        configs.closeWindow = { [weak self] in self?.removed($0) }
    }

    var hasWindow: Bool { windows.layout.windows.contains { window($0.id) != nil } }

    /// `model` is the default config's unless given
    func show(_ mode: WindowState.Mode = .updates, in model: AppModel? = nil) {
        let model = model ?? configs.primary
        open(model)
        // After it, which can keep the combined view's page
        windows.state(model).mode = mode
    }

    /// The ＋ popover, filled in with `value`
    func add(_ value: String?) {
        let model = configs.primary
        open(model)
        windows.state(model).add(value, model: model)
    }

    func showProblems(in model: AppModel) {
        show(.updates, in: model)
        windows.state(model).showsProblems = true
    }

    /// The New Config sheet, on the last used tab
    func newConfig() {
        open()
        let window = windows.frontState(configs)
        window.draft = nil
        window.showsNewConfig = true
    }

    func showSettings() {
        openSettings?()
        bringToFront { NSApp.windows.first { $0.isVisible && $0.identifier?.rawValue.contains("Settings") == true } }
    }

    func open(_ model: AppModel? = nil) {
        guard let openWindow else {
            waiting.append { [weak self] in self?.open(model) }
            return
        }
        let combined = model == nil && configs.canCombine && windows.layout.front?.combined == true
        let model = model ?? (configs.hasTab(configs.active) ? configs.active : configs.model(configs.tabs.first) ?? configs.primary)
        configs.open(model)
        windows.layout.place(order.filter { configs.tabs.contains($0) })
        select(model)
        guard let shown = windows.layout.window(of: model.id)?.id else { return }
        if combined { windows.layout.setCombined(true, in: shown) }
        if let window = window(shown), window.isKeyWindow { return }
        for other in windows.layout.windows where other.id != shown && window(other.id) == nil {
            openWindow(id: WindowID.main, value: other.id)
        }
        openWindow(id: WindowID.main, value: shown)
        bringToFront { [weak self] in self?.window(shown) }
    }

    /// Software Update, What's New, or the welcome window
    func open(_ id: String) {
        guard let openWindow else {
            waiting.append { [weak self] in self?.open(id) }
            return
        }
        openWindow(id: id)
        // no window ID starts another's
        bringToFront { NSApp.windows.first { $0.isVisible && $0.identifier?.rawValue.hasPrefix(id) == true } }
    }

    private func window(_ id: TabLayout.Window.ID) -> NSWindow? {
        guard let window = open[id]?.window, window.isVisible || window.isMiniaturized else { return nil }
        return window
    }

    private func bringToFront(tries: Int = 10, _ find: @escaping () -> NSWindow?) {
        NSApp.activate()
        DispatchQueue.main.async {
            guard let window = find() else {
                guard tries > 1 else { return }
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.05) { self.bringToFront(tries: tries - 1, find) }
                return
            }
            if window.isMiniaturized { window.deminiaturize(nil) }
            window.orderFrontRegardless()
            window.makeKeyAndOrderFront(nil)
            NSApp.activate()
        }
    }

    private var order: [AppModel.ID] { configs.models.map(\.id) }

    private func select(_ model: AppModel) {
        windows.keepPage(for: model, configs)
        windows.layout.select(model.id)
        configs.activate(model)
    }

    private func openBehind(_ model: AppModel) {
        configs.open(model)
        windows.layout.place(order.filter { configs.tabs.contains($0) })
    }

    private func combine(_ id: TabLayout.Window.ID?) {
        guard configs.canCombine else { return }
        if id == nil { open() }
        guard let shown = windows.layout.window(id) ?? windows.layout.front, !shown.combined else { return }
        let page = configs.model(shown.selected).map { windows.state($0).mode } ?? .updates
        for model in configs.models {
            windows.state(model, in: shown.id).mode = page
            model.feed.filter = ""
            model.feed.showOnly(nil)
        }
        windows.layout.setCombined(true, in: shown.id)
    }

    private func closeTab(_ model: AppModel) {
        guard let shown = windows.layout.window(of: model.id) else { return }
        guard shown.tabs.count > 1 else {
            open[shown.id]?.window?.performClose(nil)
            return
        }
        windows.layout.close(model.id, order: order)
        if shown.selected == model.id, let next = configs.model(windows.layout.window(shown.id)?.selected) {
            // Stay on Following or Updates when switching
            windows.state(next).mode = windows.state(model).mode
        }
        Task { await configs.tabClosed(model) }
        activateSelected(shown.id)
    }

    private func closeOthers(_ model: AppModel) {
        guard let shown = windows.layout.window(of: model.id) else { return }
        select(model)
        for other in configs.models where other !== model && shown.tabs.contains(other.id) { closeTab(other) }
    }

    private func separate(_ model: AppModel) {
        guard let new = windows.layout.separate(model.id, order: order) else { return }
        configs.activate(model)
        openWindow?(id: WindowID.main, value: new)
        bringToFront { [weak self] in self?.window(new) }
    }

    /// Cmd+W
    private func closeFront() {
        guard let key = NSApp.keyWindow else { return }
        if configs.isOn, let id = open.first(where: { $0.value.window === key })?.key,
           let shown = windows.layout.window(id), let model = configs.model(shown.selected) {
            if shown.combined && configs.canCombine { select(model) } else { closeTab(model) }
        } else {
            key.performClose(nil)
        }
    }

    private func step(_ steps: Int) {
        guard let front = windows.layout.front, let next = configs.model(windows.layout.neighbor(in: front.id, steps: steps, order: order)) else { return }
        select(next)
    }

    private func activateSelected(_ id: TabLayout.Window.ID) {
        if let model = configs.model(windows.layout.window(id)?.selected) { configs.activate(model) }
    }

    private func removed(_ model: AppModel) {
        defer { windows.forget(model) }
        guard let shown = windows.layout.window(of: model.id) else { return }
        if !configs.canCombine { windows.layout.setCombined(false, in: shown.id) }
        windows.layout.place(order.filter { configs.tabs.contains($0) })
        windows.layout.close(model.id, order: order + [model.id])
        if windows.layout.window(shown.id) == nil {
            open[shown.id]?.window?.close()
        } else if shown.id == windows.layout.front?.id {
            activateSelected(shown.id)
        }
    }

    private static let frameKey = "NSWindow Frame \(WindowID.main)"

    func keepFrame(of window: NSWindow) {
        UserDefaults.standard.set(window.frameDescriptor, forKey: Self.frameKey)
    }

    func attach(_ window: NSWindow, _ id: TabLayout.Window.ID) {
        guard open[id]?.window !== window else { return }
        let other = windows.layout.windows.lazy.filter { $0.id != id }.compactMap { self.window($0.id) }.first
        open[id] = WeakWindow(window: window)
        window.titlebarSeparatorStyle = .none
        if let other {
            window.setFrame(other.frame.offsetBy(dx: 28, dy: -28), display: false)
        } else if let frame = UserDefaults.standard.string(forKey: Self.frameKey) {
            window.setFrame(from: frame)
        }
        Task { [weak window] in
            window?.toolbar?.layOutAgain()
            for _ in 0..<5 {
                try? await Task.sleep(for: .milliseconds(100))
                guard let toolbar = window?.toolbar, toolbar.isVisible else { return }
                if (toolbar.visibleItems?.count ?? 0) < toolbar.items.count { return toolbar.layOutAgain() }
            }
        }
    }

    func becameKey(_ id: TabLayout.Window.ID) {
        windows.layout.bringToFront(id)
        activateSelected(id)
    }

    func closed(_ id: TabLayout.Window.ID) {
        open[id] = nil
        guard let tabs = windows.layout.window(id)?.tabs else { return }
        windows.layout.closeWindow(id)
        let models = configs.models.filter { tabs.contains($0.id) }
        Task { for model in models { await configs.tabClosed(model) } }
    }

    fileprivate func connect(open: OpenWindowAction, settings: OpenSettingsAction) {
        openWindow = open
        openSettings = settings
        isConnected = true
        connected?()
        let asked = waiting
        waiting = []
        for open in asked { open() }
    }
}

/// Zero-size view that captures SwiftUI's window actions for `Router`
struct SceneBridge: View {
    let router: Router
    @Environment(\.openWindow) private var openWindow
    @Environment(\.openSettings) private var openSettings

    var body: some View {
        Color.clear
            .frame(width: 0, height: 0)
            .onAppear { router.connect(open: openWindow, settings: openSettings) }
    }
}

private extension NSToolbar {
    func layOutAgain() {
        guard isVisible else { return }
        isVisible = false
        isVisible = true
    }
}
