import AppKit
import SwiftUI
import YoupdatedKit
import YoupdatedUI

/// Wires the model to macOS: the menu bar item or Dock icon, the app icon, notifications, the URL
/// scheme, Services, wake, and quitting
@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    /// For App Intents
    private(set) static var shared: AppDelegate?

    let platform = MacPlatform()
    let router: Router
    let updater = Updater()
    let loginItem = LoginItem()
    let notificationPermission = NotificationPermission()
    let removal = Removal()
    let configs: ConfigsModel
    let preferences: AppPreferences
    let defaults = AppDefaults()
    var model: AppModel { configs.primary }
    private let configWatcher = ConfigWatcher()
    private let network = NetworkMonitor()
    private var statusItem: StatusItemController?
    private var appIcon: AppIconController?
    private var shareInbox: ShareInbox?
    private var welcoming = false
    private var owesWhatsNew = false
    private var asking: Set<AppModel.ID> = []

    /// dev build from scripts/make-dev-app.sh
    static var isDevelopment: Bool {
        Bundle.main.object(forInfoDictionaryKey: "YoupdatedDevelopment") as? Bool ?? false
    }

    static var appVersion: String {
        Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "0.0.0"
    }

    override init() {
        let platform = platform, defaults = defaults
        let preferences = AppPreferences(defaults)
        self.preferences = preferences
        configs = ConfigsModel(
            make: { target, name in
                AppModel(
                    launch: { try ProcessTransport(command: EngineCommand.resolve(files: target.files)) },
                    platform: platform, defaults: defaults.copy(), preferences: preferences, target: target,
                    configName: name, appVersion: Self.appVersion)
            },
            helper: { try ProcessTransport(command: EngineCommand.resolve(files: $0)) },
            defaults: defaults, allowed: EngineCommand.allowsMultipleConfigs(), appVersion: Self.appVersion)
        router = Router(configs: configs)
        super.init()
        Self.shared = self
    }

    func applicationWillFinishLaunching(_ notification: Notification) {
        if preferences.presence.showsDockIcon {
            NSApp.setActivationPolicy(.regular)
        }
    }

    private func keepShortcutsCurrent() {
        NSEvent.addLocalMonitorForEvents(matching: .keyDown) { event in
            if !event.modifierFlags.isDisjoint(with: [.command, .control]) {
                for case let menu? in NSApp.mainMenu?.items.map(\.submenu) ?? [] { menu.delegate?.menuNeedsUpdate?(menu) }
            }
            return event
        }
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        let atLogin = Self.launchedAtLogin
        statusItem = StatusItemController(configs: configs, preferences: preferences, router: router, updater: updater)
        appIcon = AppIconController(preferences: preferences)
        followPresence()
        keepShortcutsCurrent()
        platform.notifications.start()
        platform.notifications.respond = { [weak self] action, ids, url, config in
            await self?.respond(action, ids: ids, url: url, config: config)
        }
        configs.showConfig = { [weak self] in self?.router.show(.updates, in: $0) }
        platform.notifications.download = { [weak self] in self?.showUpdate() }
        platform.notifications.showInbox = { [weak self] config in
            self?.router.show(.updates, in: self?.configs.model(named: config))
        }
        NSApp.servicesProvider = ServicesProvider { [weak self] value in self?.add(value) }
        NSUpdateDynamicServices()
        configWatcher.changed = { [weak self] path in
            for model in self?.configs.models ?? [] where model.status?.configPath == path {
                Task { await model.configChanged() }
            }
        }
        configWatcher.listChanged = { [weak self] in Task { await self?.configs.refresh() } }
        shareInbox = ShareInbox { [weak self] value in self?.add(value) }

        NSWorkspace.shared.notificationCenter.addObserver(
            forName: NSWorkspace.didWakeNotification, object: nil, queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated {
                guard let self else { return }
                Task { await self.configs.didWake() }
            }
        }
        NSWorkspace.shared.notificationCenter.addObserver(
            forName: NSWorkspace.willSleepNotification, object: nil, queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated { self?.configs.willSleep() }
        }
        // Lock when the screen locks
        let screenLocked: @Sendable (Notification) -> Void = { [weak self] _ in
            MainActor.assumeIsolated {
                guard let self else { return }
                Task { await self.configs.screenLocked() }
            }
        }
        DistributedNotificationCenter.default().addObserver(
            forName: Notification.Name("com.apple.screenIsLocked"), object: nil, queue: .main, using: screenLocked)
        NSWorkspace.shared.notificationCenter.addObserver(
            forName: NSWorkspace.sessionDidResignActiveNotification, object: nil, queue: .main, using: screenLocked)

        // Before the launch's check, which waits when there's no network
        network.start { [weak self] available in self?.configs.networkChanged(available: available) }

        let launchedBefore = defaults.launchedBefore
        firstLaunch()
        switch updater.launched(model: model, launchedBefore: launchedBefore) {
        case .updated: owesWhatsNew = true
        case .updateFailed(let version): Task { self.updateFailed(version) }
        case .nothing: break
        }
        if !launchedBefore {
            welcoming = true
            router.open(WindowID.welcome)
        } else if preferences.presence.showsDockIcon && !atLogin {
            if configs.isOn {
                configs.started = { [weak self] in
                    guard let self, !self.configs.tabs.isEmpty else { return }
                    self.router.open()
                }
            } else {
                router.open()
            }
        }
        Task {
            await configs.launch()
            follow()
        }
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        Task {
            await configs.quit()
            sender.reply(toApplicationShouldTerminate: true)
        }
        return .terminateLater
    }

    func applicationDidBecomeActive(_ notification: Notification) {
        Task { await configs.refresh() }
    }

    /// agent app must keep running with all windows closed
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        false
    }

    func applicationDockMenu(_ sender: NSApplication) -> NSMenu? {
        statusItem?.dockMenu()
    }

    private static var launchedAtLogin: Bool {
        guard let event = NSAppleEventManager.shared().currentAppleEvent, event.eventID == kAEOpenApplication else { return false }
        return event.paramDescriptor(forKeyword: keyAEPropData)?.enumCodeValue == keyAELaunchedAsLogInItem
    }

    private func followPresence() {
        withObservationTracking {
            _ = preferences.presence
        } onChange: { [weak self] in
            Task { @MainActor in
                self?.presenceChanged()
                self?.followPresence()
            }
        }
    }

    private func presenceChanged() {
        let policy: NSApplication.ActivationPolicy = preferences.presence.showsDockIcon ? .regular : .accessory
        guard NSApp.activationPolicy() != policy else { return }
        let key = NSApp.keyWindow
        NSApp.setActivationPolicy(policy)
        appIcon?.reapply()
        DispatchQueue.main.async {
            (NSApp as TakesFocus).activate(ignoringOtherApps: true)
            key?.makeKeyAndOrderFront(nil)
        }
    }

    /// Opening the app again from Finder, Spotlight, or the Dock shows the window
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !flag { router.open() }
        return true
    }

    func application(_ application: NSApplication, open urls: [URL]) {
        for url in urls {
            switch DeepLink(url: url) {
            case .add(let value): add(value)
            case .open: router.show(.updates)
            case .check: Task { await configs.checkAll() }
            case nil: break
            }
        }
    }

    /// A link from: menu bar, Services, Share extension, youpdated:// link
    func add(_ value: String) {
        router.add(value)
    }

    private func respond(_ action: AppModel.NotificationAction, ids: [String], url: URL?, config: ConfigName) async -> Date? {
        await configs.respond(action, itemIds: ids, url: url, config: config)
    }

    /// Software Update for the newest version: its notes, then Install and Relaunch
    func showUpdate() {
        guard let (update, model) = configs.appUpdate else {
            router.show(.updates)
            return
        }
        updater.prepare(update, model: model)
        router.open(WindowID.update)
    }

    func startFollowing() {
        welcoming = false
        if model.isFirstRun || model.isEmptySetup {
            router.show(.updates)
        } else {
            router.add(nil)
        }
    }

    private func updateFailed(_ version: String) {
        let alert = NSAlert()
        alert.messageText = String(localized: "Youpdated couldn't update to \(version)")
        alert.informativeText = String(localized: "Still \(model.appVersion). You can download the update from its release page and drag it over this copy.")
        alert.addButton(withTitle: String(localized: "Open Release Page"))
        alert.addButton(withTitle: String(localized: "OK"))
        NSApp.activate()
        if alert.runModal() == .alertFirstButtonReturn {
            NSWorkspace.shared.open(AppUpdate.releasePage(version: version))
        }
        updater.dismissFailedUpdate()
    }

    /// Start at login is on by default
    private func firstLaunch() {
        guard !defaults.launchedBefore else { return }
        defaults.launchedBefore = true
        if !Self.isDevelopment && !loginItem.enabled {
            loginItem.set(true)
        }
    }

    /// Prompts with the models' state
    private func follow() {
        withObservationTracking {
            _ = configs.tabs
            for model in configs.models {
                _ = model.needsPassphrase
                _ = model.isFirstRun
                _ = model.needsUserAgentConfirmation
                _ = model.status?.configPath
                _ = model.inbox.loaded
            }
        } onChange: { [weak self] in
            Task { @MainActor in
                self?.react()
                self?.follow()
            }
        }
        react()
    }

    private func react() {
        // locked: the window asks for the passphrase. Unconfirmed user agent: it asks about that
        for model in configs.models where configs.hasTab(model) {
            if model.needsPassphrase || (model.isFirstRun && !welcoming) || model.needsUserAgentConfirmation {
                let waits = configs.isOn && model.needsPassphrase && router.hasWindow
                if asking.insert(model.id).inserted && !waits { router.show(.updates, in: model) }
            } else {
                asking.remove(model.id)
            }
        }
        asking = asking.filter { id in configs.tabs.contains(id) }
        if owesWhatsNew && model.inbox.loaded && !model.needsPassphrase {
            owesWhatsNew = false
            updater.showWhatsNew(model: model)
            router.open(WindowID.whatsNew)
        }
        let listed = configs.configs.isEmpty ? [] : configs.models.compactMap { configs.info($0)?.configPath }
        configWatcher.watch(listed + configs.models.compactMap(\.status?.configPath))
    }
}

/// "Watch with Youpdated" in the Services menu, for selected links and text
@MainActor
final class ServicesProvider: NSObject {
    private let handle: (String) -> Void

    init(handle: @escaping (String) -> Void) {
        self.handle = handle
    }

    @objc func watchWithYoupdated(_ pasteboard: NSPasteboard, userData: String?, error: AutoreleasingUnsafeMutablePointer<NSString?>) {
        let text = pasteboard.string(forType: .URL) ?? pasteboard.string(forType: .string) ?? ""
        guard let value = DeepLink.watchValue(from: text) else {
            error.pointee = String(localized: "There's no link or name to watch in the selection.") as NSString
            return
        }
        handle(value)
    }
}

@MainActor
private protocol TakesFocus {
    func activate(ignoringOtherApps flag: Bool)
}

extension NSApplication: TakesFocus {}
