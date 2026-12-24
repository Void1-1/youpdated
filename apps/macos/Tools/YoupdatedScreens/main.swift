// Renders the window with contract fixtures, in light and dark, for review.
// swift run --package-path apps/macos YoupdatedScreens <output folder> [configs]
// `configs` renders only the multiple configs ones

import AppKit
import SwiftUI
import YoupdatedKit
import YoupdatedUI

let output = URL(filePath: CommandLine.arguments.dropFirst().first ?? "screens", relativeTo: URL.currentDirectory())
let fixtures = URL(filePath: #filePath)
    .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()  // macos
    .deletingLastPathComponent()  // apps
    .appending(path: "contract/v1/fixtures")
// within six hours of the fixtures' last check, so nothing is due
let now = ContractCoding.parseTimestamp("2026-10-29T13:30:00Z")!
// each model's defaults
let scratch = FileManager.default.temporaryDirectory.appending(path: "youpdated-screens-\(UUID().uuidString)")

/// Draws into its own frame wherever it's put, so it can sit off every screen
final class OffscreenWindow: NSWindow {
    override func constrainFrameRect(_ frameRect: NSRect, to screen: NSScreen?) -> NSRect { frameRect }
}

@MainActor
final class QuietPlatform: AppPlatform {
    func post(_ notifications: [NotificationContent]) {}
    func schedule(_ notifications: [NotificationContent], at date: Date) {}
    func withdraw(itemIds: [String], config: ConfigName) {}
    func storedKey(for config: ConfigName) -> String? { nil }
    func storeKey(_ key: String?, for config: ConfigName) {}
    func authenticate(reason: String) async -> Bool { false }
    func idleTime() -> TimeInterval { 0 }
    func open(_ url: URL) {}
    var snapshotURL: URL? { nil }
    func snapshotWritten() {}
}

func fixtureReply(_ name: String) -> [String: Any] {
    let data = try! Data(contentsOf: fixtures.appending(path: "\(name).json"))
    let body = try! JSONSerialization.jsonObject(with: data) as! [String: Any]
    return body["reply"] as! [String: Any]
}

func inboxWithNotes() -> [String: Any] {
    var reply = fixtureReply("inbox.list/ok")
    var items = reply["items"] as! [[String: Any]]
    if let index = items.firstIndex(where: { $0["source"] as? String == "git" && $0["starred"] as? Bool == false }) {
        items[index]["body"] = """
        Security fixes for `ssl` and `email`, plus a regression fix in `asyncio`.

        - gh-12345: Fix a crash in `ssl.SSLContext.load_cert_chain` with an empty password.
        - gh-12346: `email.utils.parseaddr` no longer accepts malformed addresses.
        - gh-12347: Fix `asyncio.TaskGroup` canceling a finished task.

        See the [changelog](https://docs.python.org/3.14/whatsnew/changelog.html) for everything else.
        """
    }
    reply["items"] = items
    return reply
}

@MainActor
func makeModel(replies: [String: [String: Any]] = [:], network: Bool = true) async -> (AppModel, ReplayTransport) {
    let transport = ReplayTransport(fixtures: fixtures, replies: replies)
    // by path, in a folder removed on exit, as a named suite would stay in ~/Library/Preferences
    let defaults = AppDefaults(UserDefaults(suiteName: scratch.appending(path: UUID().uuidString).path)!)
    let model = AppModel(launch: { transport }, platform: QuietPlatform(), defaults: defaults,
                         appVersion: "1.0.0", now: { now })
    model.networkChanged(available: network)
    await model.launch()
    return (model, transport)
}

@MainActor
func render(
    _ name: String, size: CGSize, toolbar: Bool = true, title: String = "Youpdated",
    after: (@MainActor () async -> Void)? = nil, @ViewBuilder _ content: () -> some View
) async throws {
    for dark in [false, true] {
        let controller = NSHostingController(rootView: content())
        if toolbar { controller.sceneBridgingOptions = [.toolbars, .title] }
        let style: NSWindow.StyleMask = toolbar ? [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView] : [.borderless]
        let window = OffscreenWindow(contentRect: NSRect(origin: .zero, size: size), styleMask: style, backing: .buffered, defer: false)
        window.contentViewController = controller
        window.title = title
        window.toolbarStyle = .unified
        window.appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
        window.backgroundColor = .windowBackgroundColor
        window.setFrame(NSRect(origin: CGPoint(x: -30000, y: -30000), size: size), display: false)
        window.alphaValue = 0
        window.orderFrontRegardless()
        try await Task.sleep(for: .milliseconds(600))
        if let after {
            await after()
            try await Task.sleep(for: .milliseconds(1500))
        }
        try await Task.sleep(for: .milliseconds(600))
        window.displayIfNeeded()
        let view = window.contentView!.superview ?? window.contentView!
        guard let bitmap = view.bitmapImageRepForCachingDisplay(in: view.bounds) else { continue }
        view.cacheDisplay(in: view.bounds, to: bitmap)
        let file = output.appending(path: "\(name)-\(dark ? "dark" : "light").png")
        try bitmap.representation(using: .png, properties: [:])!.write(to: file)
        print(file.path)
        window.orderOut(nil)
    }
}

nonisolated func files(_ name: String) -> EngineFiles {
    let folder = "/Users/me/Library/Application Support/youpdated"
    return EngineFiles(config: "\(folder)/configs/\(name).yaml", history: "\(folder)/history/\(name)-state.sqlite3")
}

/// Default, Games, and an encrypted Work that's locked, with Default and Work open
@MainActor
func makeConfigs(default standard: String = "default", on: Bool = true) async -> ConfigsModel {
    let rows: [[String: Any]] = ["default", "games", "work"].map { name in
        ["name": name, "exists": true, "encrypted": name == "work", "default": name == standard, "error": NSNull(),
         "config_path": files(name).config, "history_path": files(name).history]
    }
    nonisolated(unsafe) let list: [String: Any] = ["ok": true, "configs": rows, "default": standard, "default_error": NSNull()]
    let defaults = AppDefaults(UserDefaults(suiteName: scratch.appending(path: UUID().uuidString).path)!)
    defaults.usesMultipleConfigs = on
    let launch: @Sendable (EngineFiles?) -> EngineTransport = { target in
        let name = target.map { URL(filePath: $0.config).deletingPathExtension().lastPathComponent } ?? standard
        var status = fixtureReply(name == "work" ? "status/locked" : "status/ok")
        status["config_path"] = files(name).config
        status["history_path"] = files(name).history
        return ReplayTransport(fixtures: fixtures, replies: ["configs.list": list, "status": status])
    }
    let configs = ConfigsModel(
        make: { target, name in
            AppModel(launch: { launch(target.files) }, platform: QuietPlatform(), defaults: defaults.copy(),
                     target: target, configName: name, appVersion: "1.0.0", now: { now })
        },
        helper: { launch($0) }, defaults: defaults, appVersion: "1.0.0")
    await configs.launch()
    if on, let work = configs.models.first(where: { $0.configName.value == "work" }) { configs.open(work) }
    try? await Task.sleep(for: .milliseconds(300))
    return configs
}

@MainActor
func renderConfigs(_ updater: Updater) async throws {
    let configs = await makeConfigs()
    let work = configs.models.first { $0.configName.value == "work" }!
    let pane: @MainActor (ConfigsModel, SettingsView.Pane, AppModel) -> AnyView = { configs, pane, model in
        let navigation = SettingsNavigation(pane: pane)
        navigation.config = model.id
        return AnyView(SettingsPaneView(pane).environment(model).environment(configs).environment(navigation)
            .environment(ConfigWindows()).environment(Removal()).environment(LoginItem()).environment(NotificationPermission())
            .frame(width: 480).padding(20))
    }
    for model in [configs.primary, work] {
        try await render("configs-\(model.configName.value)", size: CGSize(width: 520, height: 740), title: "Configs") {
            pane(configs, .configs, model)
        }
    }
    let moved = await makeConfigs(default: "work")
    try await render("configs-set-default", size: CGSize(width: 520, height: 760), title: "Configs") {
        pane(moved, .configs, moved.models[0])
    }
    try await render("configs-advanced-on", size: CGSize(width: 520, height: 640), title: "Advanced") {
        pane(configs, .advanced, configs.primary)
    }
    let off = await makeConfigs(on: false)
    try await render("configs-advanced-off", size: CGSize(width: 520, height: 600), title: "Advanced") {
        pane(off, .advanced, off.primary)
    }
    try await render("configs-general", size: CGSize(width: 520, height: 380), title: "General") {
        pane(configs, .general, configs.primary)
    }
    try await render("configs-privacy", size: CGSize(width: 520, height: 760), title: "Privacy") {
        pane(configs, .privacy, configs.primary)
    }
    try await render("configs-privacy-locked", size: CGSize(width: 520, height: 420), title: "Privacy") {
        pane(configs, .privacy, work)
    }
    try await render("configs-merge", size: CGSize(width: 460, height: 560), toolbar: false) {
        MergeSheet {}.environment(configs).background(Color(nsColor: .windowBackgroundColor))
    }
    try await render("configs-new", size: CGSize(width: 440, height: 360), toolbar: false) {
        NewConfigSheet().environment(configs).background(Color(nsColor: .windowBackgroundColor))
    }
    try await render("configs-locked", size: CGSize(width: 600, height: 480), title: "Work") {
        AppWindowView().environment(work).environment(WindowState()).environment(updater).environment(configs)
    }
    configs.primary.add.fill("https://github.com/python/cpython")
    try await Task.sleep(for: .milliseconds(300))
    try await render("configs-add", size: CGSize(width: 360, height: 380), toolbar: false) {
        AddPanel().environment(configs.primary).environment(WindowState()).environment(updater).environment(configs)
            .background(Color(nsColor: .windowBackgroundColor))
    }
    for dark in [false, true] {
        let alert = TurnOffAlert.make(open: ["Games", "Work"], into: "Default")
        alert.icon = NSImage(contentsOf: fixtures.appending(
            path: "../../../macos/Resources/Assets.xcassets/AppIcon.appiconset/icon_256x256.png").standardizedFileURL)
        alert.layout()
        let window = alert.window
        window.appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
        window.setFrameOrigin(CGPoint(x: -30000, y: -30000))
        window.alphaValue = 0
        window.orderFrontRegardless()
        try await Task.sleep(for: .milliseconds(600))
        window.displayIfNeeded()
        let view = window.contentView!.superview ?? window.contentView!
        if let bitmap = view.bitmapImageRepForCachingDisplay(in: view.bounds) {
            view.cacheDisplay(in: view.bounds, to: bitmap)
            let file = output.appending(path: "configs-turn-off-\(dark ? "dark" : "light").png")
            try bitmap.representation(using: .png, properties: [:])!.write(to: file)
            print(file.path)
        }
        window.orderOut(nil)
    }
}

@MainActor
func run() async throws {
    try FileManager.default.createDirectory(at: output, withIntermediateDirectories: true)
    let updater = Updater()
    try await renderConfigs(updater)
    if CommandLine.arguments.dropFirst(2).first == "configs" { return }

    // the feed, with cpython expanded
    let (feedModel, _) = await makeModel(replies: ["inbox.list": inboxWithNotes()])
    let feedWindow = WindowState()
    let expand: @MainActor () async -> Void = {
        // unread again, as if just found, so each pass starts from the same feed
        let cpython = { feedModel.feed.layout.cards.first { $0.target.source == "git" && !$0.starred } }
        feedModel.feed.collapse()
        if let card = cpython() { await feedModel.feed.setRead(false, card) }
        feedModel.feed.settle()
        if let card = cpython() { feedModel.feed.expand(card) }
    }
    try await render("feed-expanded", size: CGSize(width: 600, height: 860), after: expand) {
        AppWindowView().environment(feedModel).environment(feedWindow).environment(updater)
    }

    // the feed in Compact density
    let (compactModel, _) = await makeModel(replies: ["inbox.list": inboxWithNotes()])
    compactModel.viewOptions.density = .compact
    try await render("feed-compact", size: CGSize(width: 600, height: 560)) {
        AppWindowView().environment(compactModel).environment(WindowState()).environment(updater)
    }

    // Settings → View
    let (settingsModel, _) = await makeModel()
    try await render("settings-view", size: CGSize(width: 520, height: 470), title: "View") {
        SettingsPaneView(.view).environment(settingsModel).frame(width: 480).padding(20)
    }

    // Settings → Privacy
    let (privacyModel, _) = await makeModel()
    await privacyModel.loadPrivacy()
    try await render("settings-privacy", size: CGSize(width: 520, height: 640), title: "Privacy") {
        SettingsPaneView(.privacy).environment(privacyModel).frame(width: 480).padding(20)
    }

    // Settings → Privacy, encrypted: Lock Automatically
    var encryptedStatus = fixtureReply("status/ok")
    encryptedStatus["encrypted"] = ["config": true, "history": true]
    let (encryptedModel, _) = await makeModel(replies: ["status": encryptedStatus])
    await encryptedModel.loadPrivacy()
    try await render("settings-privacy-encrypted", size: CGSize(width: 520, height: 900), title: "Privacy") {
        SettingsPaneView(.privacy).environment(encryptedModel).frame(width: 480).padding(20)
    }

    // Settings → Advanced
    let (advancedModel, _) = await makeModel()
    try await render("settings-advanced", size: CGSize(width: 520, height: 520), title: "Advanced") {
        SettingsPaneView(.advanced).environment(advancedModel).environment(Removal()).frame(width: 480).padding(20)
    }

    // a target with no updates, filtered in Following
    let (quietModel, _) = await makeModel()
    if let quiet = quietModel.sources.targets.first(where: { target in
        !target.starred && !quietModel.inbox.items.contains { $0.targetKey == target.id }
    }) {
        quietModel.feed.showOnly(quiet.ref)
    }
    try await render("feed-quiet-target", size: CGSize(width: 600, height: 360)) {
        AppWindowView().environment(quietModel).environment(WindowState()).environment(updater)
    }

    // Following
    let followingWindow = WindowState()
    followingWindow.mode = .following
    let (followingModel, _) = await makeModel()
    try await render("following", size: CGSize(width: 600, height: 640)) {
        AppWindowView().environment(followingModel).environment(followingWindow).environment(updater)
    }

    // the Filters sheet
    let (filtersModel, _) = await makeModel()
    if let own = filtersModel.sources.selfTarget {
        try await render("filters-sheet", size: CGSize(width: 440, height: 520), toolbar: false) {
            FiltersSheet(target: own).environment(filtersModel).environment(updater)
                .background(Color(nsColor: .windowBackgroundColor))
        }
    }

    // the Add popover's contents, with a preview
    let (addModel, _) = await makeModel()
    addModel.add.fill("https://github.com/python/cpython")
    try await Task.sleep(for: .milliseconds(300))
    try await render("add-popover", size: CGSize(width: 360, height: 330), toolbar: false) {
        AddPanel().environment(addModel).environment(WindowState()).environment(updater)
            .background(Color(nsColor: .windowBackgroundColor))
    }

    // the Add popover after an ambiguous name, with npm picked
    let ambiguous: [String: Any] = ["ok": false, "error": [
        "code": "ambiguous", "message": "`express` could be homebrew or npm or pypi", "choices": ["homebrew", "npm", "pypi"],
    ]]
    let (choiceModel, choiceEngine) = await makeModel(replies: ["targets.preview": ambiguous])
    choiceModel.add.fill("express")
    try await Task.sleep(for: .milliseconds(300))
    choiceEngine.answer("targets.preview", with: fixtureReply("targets.preview/picked"))
    await choiceModel.add.pick("npm")
    try await render("add-ambiguous", size: CGSize(width: 360, height: 360), toolbar: false) {
        AddPanel().environment(choiceModel).environment(WindowState()).environment(updater)
            .background(Color(nsColor: .windowBackgroundColor))
    }

    // the Add popover with more sources than fit on one row
    let many: [String: Any] = ["ok": false, "error": [
        "code": "ambiguous", "message": "`com.foo.bar` could be many",
        "choices": ["appstore", "fdroid", "flathub", "homebrew", "modrinth", "npm", "nuget", "pypi", "rubygems", "winget"],
    ]]
    let (manyModel, manyEngine) = await makeModel(replies: ["targets.preview": many])
    manyModel.add.fill("com.foo.bar")
    try await Task.sleep(for: .milliseconds(300))
    try await render("add-many-choices", size: CGSize(width: 360, height: 260), toolbar: false) {
        AddPanel().environment(manyModel).environment(WindowState()).environment(updater)
            .background(Color(nsColor: .windowBackgroundColor))
    }
    manyEngine.answer("targets.preview", with: fixtureReply("targets.preview/picked"))
    await manyModel.add.pick("npm")
    try await render("add-many-picked", size: CGSize(width: 360, height: 400), toolbar: false) {
        AddPanel().environment(manyModel).environment(WindowState()).environment(updater)
            .background(Color(nsColor: .windowBackgroundColor))
    }

    // offline: the status line, Follow Later, and the pending additions, one of which couldn't be added
    let failed = fixtureReply("pending.resolve/failed")
    let (offlineModel, _) = await makeModel(replies: [
        "pending.list": ["ok": true, "items": failed["items"]!],
        "targets.preview": fixtureReply("targets.preview/unreachable"),
    ], network: false)
    try await render("offline", size: CGSize(width: 600, height: 420)) {
        AppWindowView().environment(offlineModel).environment(WindowState()).environment(updater)
    }
    let pendingWindow = WindowState()
    pendingWindow.mode = .following
    try await render("offline-pending", size: CGSize(width: 600, height: 420)) {
        AppWindowView().environment(offlineModel).environment(pendingWindow).environment(updater)
    }
    offlineModel.add.fill("wget")
    try await Task.sleep(for: .milliseconds(300))
    try await render("offline-add", size: CGSize(width: 360, height: 330), toolbar: false) {
        AddPanel().environment(offlineModel).environment(WindowState()).environment(updater)
            .background(Color(nsColor: .windowBackgroundColor))
    }

    // first launch: nothing followed but Youpdated itself
    var targets = fixtureReply("targets.list/ok")
    targets["targets"] = Array((targets["targets"] as! [[String: Any]]).prefix(1))
    let (firstModel, _) = await makeModel(replies: [
        "targets.list": targets,
        "inbox.list": ["ok": true, "items": [], "cursor": NSNull(), "total": 0, "unread": 0],
        "problems.list": ["ok": true, "problems": [], "checked_at": NSNull()],
    ])
    let (welcomeModel, _) = await makeModel()
    for page in Bundle.main.bundleIdentifier == nil ? [0, 1, 3] : [0, 1, 2, 3] {
        try await render("welcome-\(page + 1)", size: CGSize(width: 560, height: 548), title: "") {
            WelcomeView(page: page) {}
                .environment(welcomeModel).environment(LoginItem()).environment(NotificationPermission())
        }
    }

    // Software Update, with notes from app.release
    let (updateModel, _) = await makeModel()
    let update = AppUpdate(
        version: "0.12.0", tag: "app-macos-v0.12.0", itemId: "i_update", releaseURL: nil,
        downloadURL: URL(string: "https://github.com/Void1-1/youpdated/releases/download/app-macos-v0.12.0/Youpdated-0.12.0-macOS.dmg")!,
        notes: nil, published: nil)
    let bundle = scratch.appending(path: "Applications/Youpdated.app")
    try FileManager.default.createDirectory(at: bundle, withIntermediateDirectories: true)
    let installer = Updater(bundle: bundle, development: false)
    installer.prepare(update, model: updateModel)
    try await render("software-update", size: UpdateWindow.size, title: "Software Update") {
        UpdateWindowView().environment(updateModel).environment(installer)
    }
    let developer = Updater(bundle: bundle, development: true)
    developer.prepare(update, model: updateModel)
    try await render("software-update-development", size: UpdateWindow.size, title: "Software Update") {
        UpdateWindowView().environment(updateModel).environment(developer)
    }
    var privacy = fixtureReply("privacy.get/ok")
    var options = privacy["privacy"] as! [String: Any]
    options["proxy"] = "socks5://me:secret@127.0.0.1:9050"
    privacy["privacy"] = options
    let (proxiedModel, _) = await makeModel(replies: ["privacy.get": privacy])
    await proxiedModel.loadPrivacy()
    let failing = Updater(bundle: bundle, development: false)
    failing.prepare(update, model: proxiedModel)
    try await Task.sleep(for: .milliseconds(300))
    failing.install(model: proxiedModel)
    try await render("software-update-failed", size: UpdateWindow.size, title: "Software Update") {
        UpdateWindowView().environment(proxiedModel).environment(failing)
    }
    updater.prepare(update, model: updateModel)
    updater.showWhatsNew(model: updateModel)
    try await render("whats-new", size: UpdateWindow.size, title: "What's New") {
        WhatsNewView().environment(updater)
    }

    try await render("first-launch", size: CGSize(width: 560, height: 720)) {
        AppWindowView().environment(firstModel).environment(WindowState()).environment(updater)
    }
    try await render("first-launch-smallest", size: CGSize(width: 460, height: 480)) {
        AppWindowView().environment(firstModel).environment(WindowState()).environment(updater)
    }

    var inbox = inboxWithNotes()
    var items = inbox["items"] as! [[String: Any]]
    if let index = items.firstIndex(where: { $0["starred"] as? Bool == true }) {
        items[index]["title"] = "app-macos-v1.1.0"
        items[index]["version"] = "app-macos-v1.1.0"
        items[index]["url"] = "https://github.com/Void1-1/youpdated/releases/tag/app-macos-v1.1.0"
        items[index]["read"] = false
    }
    inbox["items"] = items
    let (selfModel, _) = await makeModel(replies: ["inbox.list": inbox])
    try await render("feed-app-update", size: CGSize(width: 600, height: 560)) {
        AppWindowView().environment(selfModel).environment(WindowState()).environment(updater)
    }
    try await render("settings-about", size: CGSize(width: 520, height: 960), title: "About") {
        SettingsPaneView(.about).environment(selfModel).environment(updater).frame(width: 480).padding(20)
    }

    // locked
    let locked = fixtureReply("status/locked")
    let (lockedModel, _) = await makeModel(replies: ["status": locked])
    try await render("locked", size: CGSize(width: 600, height: 560)) {
        AppWindowView().environment(lockedModel).environment(WindowState()).environment(updater)
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
Task { @MainActor in
    do {
        try await run()
        try? FileManager.default.removeItem(at: scratch)
        exit(0)
    } catch {
        try? FileManager.default.removeItem(at: scratch)
        FileHandle.standardError.write(Data("\(error)\n".utf8))
        exit(1)
    }
}
app.run()
