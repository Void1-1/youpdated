import AppKit
import SwiftUI
import YoupdatedKit
import YoupdatedUI

/// The menu bar item (AppKit `NSStatusItem` not `MenuBarExtra`), and in the Dock, the badge and menu
@MainActor
final class StatusItemController: NSObject, NSMenuDelegate, NSWindowDelegate {
    private let configs: ConfigsModel
    private let preferences: AppPreferences
    private let router: Router
    private let updater: Updater
    private let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    private let menu = NSMenu()
    private var changingVisibility = false
    private var visibility: NSKeyValueObservation?

    static let shownRows = 5
    /// In each config's section while multiple configs are on
    static let sectionRows = 3

    /// What a menu item is about
    private final class Subject: NSObject {
        let model: AppModel
        let row: InboxRow?

        init(_ model: AppModel, row: InboxRow? = nil) {
            self.model = model
            self.row = row
        }
    }

    init(configs: ConfigsModel, preferences: AppPreferences, router: Router, updater: Updater) {
        self.configs = configs
        self.preferences = preferences
        self.router = router
        self.updater = updater
        super.init()
        item.behavior = .removalAllowed
        item.autosaveName = "Youpdated"
        menu.delegate = self
        menu.autoenablesItems = false
        item.menu = menu
        if let button = item.button {
            // SwiftUI's window actions, for Router; it lives as long as the menu bar item
            let bridge = NSHostingView(rootView: SceneBridge(router: router))
            bridge.frame = NSRect(x: 0, y: 0, width: 1, height: 1)
            button.addSubview(bridge)
            button.window?.registerForDraggedTypes([.URL, .string])
            button.window?.delegate = self
        }
        router.connected = { [weak self] in self?.updateVisibility() }
        // Cmd+dragging the item out of the menu bar moves it to the Dock
        visibility = item.observe(\.isVisible) { [weak self] _, _ in
            MainActor.assumeIsolated {
                guard let self, !self.changingVisibility, !self.item.isVisible, self.preferences.presence.showsMenuBarItem else { return }
                self.preferences.presence = .dock
            }
        }
        observe()
    }

    func dockMenu() -> NSMenu {
        let dock = NSMenu()
        dock.autoenablesItems = false
        fill(dock, dock: true)
        return dock
    }

    private func updateVisibility() {
        if preferences.presence.showsMenuBarItem {
            item.length = NSStatusItem.variableLength
            setVisible(true)
        } else if router.isConnected {
            setVisible(false)
        } else {
            item.length = 0
        }
    }

    private func setVisible(_ visible: Bool) {
        guard item.isVisible != visible else { return }
        changingVisibility = true
        item.isVisible = visible
        changingVisibility = false
    }

    private func observe() {
        withObservationTracking {
            render()
        } onChange: { [weak self] in
            Task { @MainActor in self?.observe() }
        }
    }

    private func render() {
        guard let button = item.button else { return }
        let state = configs.menuBarState
        let unread = configs.unread
        button.image = NSImage(systemSymbolName: state.symbolName(unread: unread), accessibilityDescription: state.accessibilityLabel)
            .map(Self.centered)
        let count = unread > 0 && state != .locked ? "\(unread)" : ""
        button.imagePosition = count.isEmpty ? .imageOnly : .imageLeading
        button.attributedTitle = NSAttributedString(string: count, attributes: [
            .font: NSFont.monospacedDigitSystemFont(ofSize: NSFont.menuBarFont(ofSize: 0).pointSize, weight: .medium),
        ])
        button.toolTip = headline
        button.setAccessibilityLabel(unread > 0 ? "\(state.accessibilityLabel), \(Wording.newUpdates(unread))" : state.accessibilityLabel)
        updateVisibility()
        NSApp.dockTile.badgeLabel = preferences.presence.showsDockIcon && !count.isEmpty ? count : nil
    }

    static func centered(_ symbol: NSImage) -> NSImage {
        let size = symbol.size
        let scale: CGFloat = 2
        guard let bitmap = NSBitmapImageRep(
            bitmapDataPlanes: nil, pixelsWide: Int(size.width * scale), pixelsHigh: Int(size.height * scale),
            bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
            colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0) else { return symbol }
        bitmap.size = size
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bitmap)
        symbol.draw(in: NSRect(origin: .zero, size: size))
        NSGraphicsContext.restoreGraphicsState()
        // rows count down from the top
        let inked = (0..<bitmap.pixelsHigh).filter { y in
            (0..<bitmap.pixelsWide).contains { x in (bitmap.colorAt(x: x, y: y)?.alphaComponent ?? 0) > 0.1 }
        }
        guard let top = inked.first, let bottom = inked.last else { return symbol }
        let lower = size.height / 2 - CGFloat(top + bottom + 1) / 2 / scale
        let image = NSImage(size: size, flipped: false) { rect in
            symbol.draw(in: rect.offsetBy(dx: 0, dy: -lower))
            return true
        }
        image.isTemplate = true
        image.accessibilityDescription = symbol.accessibilityDescription
        return image
    }

    private var headline: String {
        guard configs.isOn else { return headline(configs.primary) }
        let lines = configs.models.filter(\.isRunning).map { "\($0.configName.display): \(headline($0))" }
        return lines.isEmpty ? String(localized: "Youpdated") : lines.joined(separator: "\n")
    }

    private func headline(_ model: AppModel) -> String {
        if model.needsPassphrase || model.status?.locked == true {
            return String(localized: "Locked: enter the passphrase to check")
        }
        if model.needsUserAgentConfirmation {
            return String(localized: "Checks paused for a confirmation")
        }
        if model.isChecking, let progress = model.progress, progress.of > 0 {
            return String(localized: "Checking… \(progress.done) of \(progress.of)")
        }
        if model.isChecking {
            return String(localized: "Checking…")
        }
        if case .failed(let message) = model.engineState {
            return message
        }
        switch model.pause {
        case .indefinitely:
            return String(localized: "Paused")
        case .until(let end) where end > Date():
            return String(localized: "Paused until \(end.formatted(date: .omitted, time: .shortened))")
        default:
            break
        }
        let updates = model.unread == 0 ? String(localized: "No new updates") : Wording.newUpdates(model.unread)
        return [Wording.connection(model.connection), updates].compactMap { $0 }.joined(separator: " · ")
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        menu.removeAllItems()
        fill(menu, dock: false)
    }

    /// The Dock has Quit, and Settings in the app menu
    private func fill(_ menu: NSMenu, dock: Bool) {
        if configs.isOn {
            for model in configs.models { section(model, in: menu) }
        } else {
            let header = NSMenuItem(title: headline, action: nil, keyEquivalent: "")
            header.isEnabled = false
            menu.addItem(header)
            if !configs.primary.isLocked { rows(configs.primary, limit: Self.shownRows, in: menu) }
            menu.addItem(.separator())
        }

        if !configs.isOn && configs.primary.isLocked {
            menu.addItem(action(String(localized: "Unlock Youpdated…"), #selector(open(_:)), Subject(configs.primary)))
        }
        menu.addItem(action(String(localized: "Open Youpdated…"), #selector(openWindow)))
        if configs.models.contains(where: { $0.offersLock && !$0.isLocked }) {
            let title = configs.isOn ? String(localized: "Lock All") : String(localized: "Lock Youpdated")
            let lock = action(title, #selector(lock))
            lock.keyEquivalent = "l"
            lock.keyEquivalentModifierMask = [.command, .shift]
            lock.isEnabled = configs.canLock
            menu.addItem(lock)
        }
        if !configs.isOn && configs.primary.hasProblems && !configs.primary.isLocked {
            menu.addItem(action(String(localized: "Show Problems…"), #selector(openProblems(_:)), Subject(configs.primary)))
        }
        let check = action(configs.isOn ? String(localized: "Check All Now") : String(localized: "Check Now"), #selector(checkNow))
        check.isEnabled = configs.models.contains { !$0.isChecking && !$0.isLocked && $0.engine != nil }
        menu.addItem(check)

        if configs.models.contains(where: { $0.pause.isActive(at: Date()) }) {
            menu.addItem(action(String(localized: "Resume Checks"), #selector(resume)))
        } else {
            let pause = NSMenuItem(title: String(localized: "Pause"), action: nil, keyEquivalent: "")
            let options = NSMenu()
            for (option, title) in [
                (PauseOption.oneHour, String(localized: "1 Hour")),
                (.untilTomorrow, String(localized: "Until Tomorrow")),
                (.untilResumed, String(localized: "Until Resumed")),
            ] {
                let entry = action(title, #selector(pause(_:)))
                entry.representedObject = option.rawValue
                options.addItem(entry)
            }
            pause.submenu = options
            menu.addItem(pause)
        }

        // the Dock adds its own separator below
        let appUpdate = configs.appUpdate?.update
        if !dock || appUpdate != nil {
            menu.addItem(.separator())
        }
        if let update = appUpdate {
            let title: String
            if updater.busy {
                title = String(localized: "Installing Youpdated \(update.version)…")
            } else {
                title = Wording.appUpdate(update.version) + "…"
            }
            let entry = action(title, #selector(showUpdate))
            entry.image = NSImage(systemSymbolName: "arrow.down.circle", accessibilityDescription: nil)
            menu.addItem(entry)
        }
        guard !dock else { return }
        let settings = action(String(localized: "Settings…"), #selector(openSettings))
        settings.keyEquivalent = ","
        settings.image = NSImage(systemSymbolName: "gear", accessibilityDescription: nil)
        menu.addItem(settings)
        let quit = action(String(localized: "Quit Youpdated"), #selector(quit))
        quit.image = NSImage(systemSymbolName: "power", accessibilityDescription: nil)
        quit.keyEquivalent = "q"
        quit.toolTip = String(localized: "Checks stop while Youpdated is closed.")
        menu.addItem(quit)
    }

    private func section(_ model: AppModel, in menu: NSMenu) {
        let name = model.configName.display
        let locked = configs.isLocked(model)
        let state = locked ? String(localized: "Locked") : model.isRunning ? headline(model) : String(localized: "Closed")
        menu.addItem(.sectionHeader(title: "\(name) · \(state)"))
        if locked {
            menu.addItem(action(String(localized: "Unlock \(name)…"), #selector(open(_:)), Subject(model), symbol: "lock.fill"))
        } else {
            if model.isRunning { rows(model, limit: Self.sectionRows, in: menu) }
            if model.hasProblems {
                menu.addItem(action(String(localized: "Show Problems…"), #selector(openProblems(_:)), Subject(model), symbol: "exclamationmark.triangle"))
            }
            if !configs.hasTab(model) {
                menu.addItem(action(String(localized: "Open \(name)…"), #selector(open(_:)), Subject(model), symbol: "macwindow"))
            }
        }
        menu.addItem(.separator())
    }

    private func rows(_ model: AppModel, limit: Int, in menu: NSMenu) {
        let rows = model.recentUnread(limit: limit)
        for row in rows {
            menu.addItem(rowItem(row, model))
            // hold Option to open in a browser
            let browser = rowItem(row, model)
            browser.action = #selector(openRowInBrowser(_:))
            browser.keyEquivalentModifierMask = [.option]
            browser.isAlternate = true
            browser.toolTip = String(localized: "Open in your browser")
            menu.addItem(browser)
        }
        let more = model.unread - rows.reduce(0) { $0 + $1.items.count }
        if more > 0 {
            menu.addItem(action(String(localized: "and \(more) more…"), #selector(open(_:)), Subject(model), symbol: "ellipsis"))
        }
    }

    /// An update row's widest text
    static let rowWidth: CGFloat = 340
    static let nameWidth: CGFloat = 150

    private func rowItem(_ row: InboxRow, _ model: AppModel) -> NSMenuItem {
        let entry = action(row.target.display, #selector(openRow(_:)))
        let font = NSFont.menuFont(ofSize: 0)
        let name = Self.fit(row.target.display, width: Self.nameWidth, font: font) + "   "
        let more = row.items.count > 1 ? "  +\(row.items.count - 1)" : ""
        let room = Self.rowWidth - Self.width(name + more, font: font)
        let detail = Self.fit(row.newest.title, width: room, font: font) + more
        let title = NSMutableAttributedString(string: name)
        title.append(NSAttributedString(string: detail, attributes: [.foregroundColor: NSColor.secondaryLabelColor]))
        entry.attributedTitle = title
        entry.toolTip = "\(row.target.display): \(row.newest.title)"
        entry.image = NSImage(
            systemSymbolName: row.starred ? "star.fill" : SourceStyle.symbolName(row.target.source),
            accessibilityDescription: SourceLabel.label(source: row.target.source, key: row.target.key))
        entry.representedObject = Subject(model, row: row)
        return entry
    }

    static func width(_ text: String, font: NSFont) -> CGFloat {
        (text as NSString).size(withAttributes: [.font: font]).width
    }

    /// ``text`` cut to fit ``width``
    static func fit(_ text: String, width: CGFloat, font: NSFont) -> String {
        guard self.width(text, font: font) > width else { return text }
        let characters = Array(text)
        var low = 0, high = characters.count
        while low < high {
            let middle = (low + high + 1) / 2
            let candidate = String(characters[..<middle]).trimmingCharacters(in: .whitespaces) + "…"
            if self.width(candidate, font: font) <= width { low = middle } else { high = middle - 1 }
        }
        return String(characters[..<low]).trimmingCharacters(in: .whitespaces) + "…"
    }

    private func action(_ title: String, _ selector: Selector, _ subject: Subject? = nil, symbol: String? = nil) -> NSMenuItem {
        let entry = NSMenuItem(title: title, action: selector, keyEquivalent: "")
        entry.target = self
        entry.representedObject = subject
        entry.image = symbol.flatMap { NSImage(systemSymbolName: $0, accessibilityDescription: nil) }
        return entry
    }

    /// The update, expanded in the window; Youpdated's own opens Software Update
    @objc private func openRow(_ sender: NSMenuItem) {
        guard let subject = sender.representedObject as? Subject, let row = subject.row else { return }
        let model = subject.model
        if row.starred, model.appUpdate?.itemId == row.newest.id {
            showUpdate()
            return
        }
        router.show(.updates, in: model)
        model.feed.reveal(itemId: row.newest.id)
    }

    @objc private func openRowInBrowser(_ sender: NSMenuItem) {
        guard let subject = sender.representedObject as? Subject, let row = subject.row else { return }
        let model = subject.model
        if let url = URL(string: row.newest.url) {
            NSWorkspace.shared.open(url)
        }
        Task { await model.inbox.setRead(true, row) }
    }

    @objc private func open(_ sender: NSMenuItem) {
        guard let subject = sender.representedObject as? Subject else { return }
        router.show(.updates, in: subject.model)
    }

    @objc private func openProblems(_ sender: NSMenuItem) {
        guard let subject = sender.representedObject as? Subject else { return }
        router.showProblems(in: subject.model)
    }

    @objc private func openWindow() {
        if configs.isOn { router.open() } else { router.show(.updates) }
    }

    @objc private func lock() { Task { await configs.lockAll() } }
    @objc private func openSettings() { router.showSettings() }
    @objc private func checkNow() { Task { await configs.checkAll() } }
    @objc private func resume() { Task { await configs.resume() } }
    @objc private func quit() { NSApp.terminate(nil) }

    @objc private func pause(_ sender: NSMenuItem) {
        guard let raw = sender.representedObject as? String, let option = PauseOption(rawValue: raw) else { return }
        configs.pause(option)
    }

    @objc private func showUpdate() {
        AppDelegate.shared?.showUpdate()
    }

    func draggingEntered(_ sender: NSDraggingInfo) -> NSDragOperation {
        value(from: sender) == nil ? [] : .link
    }

    func draggingUpdated(_ sender: NSDraggingInfo) -> NSDragOperation {
        value(from: sender) == nil ? [] : .link
    }

    func performDragOperation(_ sender: NSDraggingInfo) -> Bool {
        guard let value = value(from: sender) else { return false }
        AppDelegate.shared?.add(value)
        return true
    }

    private func value(from info: NSDraggingInfo) -> String? {
        let pasteboard = info.draggingPasteboard
        if let url = (pasteboard.readObjects(forClasses: [NSURL.self]) as? [URL])?.first, !url.isFileURL {
            return url.absoluteString
        }
        return pasteboard.string(forType: .string).flatMap(DeepLink.watchValue(from:))
    }
}
