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
    let router = Router()
    let updater = Updater()
    let loginItem = LoginItem()
    let notificationPermission = NotificationPermission()
    let removal = Removal()
    let model: AppModel
    private let configWatcher = ConfigWatcher()
    private let network = NetworkMonitor()
    private var statusItem: StatusItemController?
    private var appIcon: AppIconController?
    private var shareInbox: ShareInbox?
    private var welcoming = false
    private var owesWhatsNew = false

    /// dev build from scripts/make-dev-app.sh
    static var isDevelopment: Bool {
        Bundle.main.object(forInfoDictionaryKey: "YoupdatedDevelopment") as? Bool ?? false
    }

    static var appVersion: String {
        Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "0.0.0"
    }

    override init() {
        let command = EngineCommand.resolve()
        model = AppModel(launch: { try ProcessTransport(command: command) }, platform: platform, appVersion: Self.appVersion)
        super.init()
        Self.shared = self
    }

    func applicationWillFinishLaunching(_ notification: Notification) {
        if model.presence.showsDockIcon {
            NSApp.setActivationPolicy(.regular)
        }
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        let atLogin = Self.launchedAtLogin
        statusItem = StatusItemController(model: model, router: router, updater: updater)
        appIcon = AppIconController(model: model)
        followPresence()
        platform.notifications.start()
        platform.notifications.respond = { [weak self] action, ids, url in
            await self?.model.respond(action, itemIds: ids, url: url)
        }
        platform.notifications.download = { [weak self] in self?.showUpdate() }
        platform.notifications.showInbox = { [weak self] in self?.router.show(.updates) }
        NSApp.servicesProvider = ServicesProvider { [weak self] value in self?.add(value) }
        NSUpdateDynamicServices()
        configWatcher.changed = { [weak self] in Task { await self?.model.configChanged() } }
        shareInbox = ShareInbox { [weak self] value in self?.add(value) }

        NSWorkspace.shared.notificationCenter.addObserver(
            forName: NSWorkspace.didWakeNotification, object: nil, queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated {
                guard let self else { return }
                Task { await self.model.didWake() }
            }
        }
        NSWorkspace.shared.notificationCenter.addObserver(
            forName: NSWorkspace.willSleepNotification, object: nil, queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated { self?.model.willSleep() }
        }
        // Lock when the screen locks
        let screenLocked: @Sendable (Notification) -> Void = { [weak self] _ in
            MainActor.assumeIsolated {
                guard let self else { return }
                Task { await self.model.screenLocked() }
            }
        }
        DistributedNotificationCenter.default().addObserver(
            forName: Notification.Name("com.apple.screenIsLocked"), object: nil, queue: .main, using: screenLocked)
        NSWorkspace.shared.notificationCenter.addObserver(
            forName: NSWorkspace.sessionDidResignActiveNotification, object: nil, queue: .main, using: screenLocked)

        // Before the launch's check, which waits when there's no network
        network.start { [weak self] available in self?.model.networkChanged(available: available) }

        let launchedBefore = model.defaults.launchedBefore
        firstLaunch()
        switch updater.launched(model: model, launchedBefore: launchedBefore) {
        case .updated: owesWhatsNew = true
        case .updateFailed(let version): Task { self.updateFailed(version) }
        case .nothing: break
        }
        if !launchedBefore {
            welcoming = true
            router.open(WindowID.welcome)
        } else if model.presence.showsDockIcon && !atLogin {
            router.open()
        }
        Task {
            await model.launch()
            configWatcher.watch(model.status?.configPath)
            follow()
        }
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        Task {
            await model.quit()
            sender.reply(toApplicationShouldTerminate: true)
        }
        return .terminateLater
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
            _ = model.presence
        } onChange: { [weak self] in
            Task { @MainActor in
                self?.presenceChanged()
                self?.followPresence()
            }
        }
    }

    private func presenceChanged() {
        let policy: NSApplication.ActivationPolicy = model.presence.showsDockIcon ? .regular : .accessory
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
            case .check: Task { await model.checkNow() }
            case nil: break
            }
        }
    }

    /// A link from: menu bar, Services, Share extension, youpdated:// link
    func add(_ value: String) {
        router.add(value, model: model)
    }

    /// Software Update for the newest version: its notes, then Install and Relaunch
    func showUpdate() {
        guard let update = model.appUpdate else {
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
            router.add(nil, model: model)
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
        guard !model.defaults.launchedBefore else { return }
        model.defaults.launchedBefore = true
        if !Self.isDevelopment && !loginItem.enabled {
            loginItem.set(true)
        }
    }

    /// Prompts with the model's state
    private func follow() {
        withObservationTracking {
            _ = model.needsPassphrase
            _ = model.isFirstRun
            _ = model.needsUserAgentConfirmation
            _ = model.status?.configPath
            _ = model.inbox.loaded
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
        if model.needsPassphrase || (model.isFirstRun && !welcoming) || model.needsUserAgentConfirmation {
            router.show(.updates)
        }
        if owesWhatsNew && model.inbox.loaded && !model.needsPassphrase {
            owesWhatsNew = false
            updater.showWhatsNew(model: model)
            router.open(WindowID.whatsNew)
        }
        configWatcher.watch(model.status?.configPath)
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
