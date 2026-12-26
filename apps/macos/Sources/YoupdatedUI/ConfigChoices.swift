import AppKit
import SwiftUI
import YoupdatedKit

extension EnvironmentValues {
    /// The configs a combined view shows
    @Entry public var combined: [AppModel]?
    /// The window showing them combined
    @Entry public var combinedWindow: TabLayout.Window.ID?
}

/// What's being added, on its way to another config
public enum Draft {
    case add(text: String, source: String?, name: String?, priority: Priority, installed: String)
    case file(URL)
}

struct FollowInPicker: View {
    let selected: AppModel?
    let configs: ConfigsModel
    let choose: (AppModel?) -> Void

    var body: some View {
        Picker(String(localized: "Follow in"), selection: Binding(
            get: { selected?.id }, set: { id in if id != selected?.id { choose(configs.model(id)) } }
        )) {
            ForEach(configs.models) { model in
                if configs.isLocked(model) {
                    Label(model.configName.display, systemImage: "lock.fill").tag(AppModel.ID?.some(model.id))
                } else {
                    Text(model.configName.display).tag(AppModel.ID?.some(model.id))
                }
            }
            Divider()
            Text(String(localized: "New Config")).tag(AppModel.ID?.none)
        }
        .fixedSize()
    }
}

extension ConfigWindows {
    static let handover = Duration.milliseconds(350)

    /// `window` has the sheet or popover it's from
    func carry(_ draft: Draft, from source: AppModel, _ window: WindowState, to target: AppModel?, _ configs: ConfigsModel) {
        window.showsAdd = false
        window.importFile = nil
        source.sources.resetImport()
        Task {
            try? await Task.sleep(for: Self.handover)
            guard let target else {
                window.draft = draft
                window.showsNewConfig = true
                return
            }
            let ready = await UnlockDialog.unlock(target, configs, self)
            resume(draft, in: ready ? target : source, shownIn: source, window)
        }
    }

    /// `shown`: the tab that keeps the + popover, which can follow in another config.
    /// `forNew`: back from a new config that was canceled, with it still chosen
    func resume(_ draft: Draft, in target: AppModel, shownIn shown: AppModel, _ window: WindowState, forNew: Bool = false) {
        switch draft {
        case .file(let url):
            open(target)
            state(target).importsToNew = forNew
            state(target).beginImport(url, model: target)
        case .add(let text, let source, _, let priority, let installed):
            target.add.isForNewConfig = forNew
            target.add.restore(text, source: source, priority: priority, installed: installed)
            guard !target.isEmptySetup || shown !== target else { return }
            window.addsTo = target.id
            window.showsAdd = true
        }
    }
}

extension ConfigWindows {
    func finish(_ draft: Draft, in model: AppModel, _ configs: ConfigsModel) {
        open(model)
        Task {
            await configs.wake(model)
            switch draft {
            case .add(let text, let source, _, let priority, let installed):
                guard await !model.add.follow(text, source: source, priority: priority, installed: installed),
                      !model.isEmptySetup
                else { return }
                state(model).showsAdd = true
            case .file(let url):
                if await !model.sources.importAll(ImportInputs.input(for: url)) { state(model).importFile = url }
            }
        }
    }
}

/// A small dialog for a config's passphrase
@MainActor
enum UnlockDialog {
    static func unlock(_ model: AppModel, _ configs: ConfigsModel, _ windows: ConfigWindows) async -> Bool {
        await configs.wake(model)
        var problem: String?
        while model.isLocked {
            let answer = await ask(model, problem)
            switch answer {
            case .cancel:
                await configs.rest(model)
                return false
            case .stored:
                if await !model.unlockWithStoredKey() { problem = model.passphraseError }
            case .passphrase(let text, let remember):
                problem = text.isEmpty
                    ? String(localized: "Enter its passphrase.")
                    : await model.unlock(text, remember: remember)
                        ? nil : model.passphraseError ?? String(localized: "It couldn't be unlocked.")
            }
        }
        guard model.engineState == .ready else {
            await configs.rest(model)
            return false
        }
        windows.openBehind(model)
        return true
    }

    /// One after another, until one is canceled
    static func unlock(_ models: [AppModel], _ configs: ConfigsModel, _ windows: ConfigWindows) {
        Task {
            for model in models where configs.isLocked(model) {
                guard await unlock(model, configs, windows) else { return }
            }
        }
    }

    enum Answer { case passphrase(String, remember: Bool?), stored, cancel }

    private static func ask(_ model: AppModel, _ problem: String?) async -> Answer {
        let (alert, field, remember) = make(model, problem)
        guard let window = NSApp.keyWindow ?? NSApp.mainWindow
                ?? NSApp.orderedWindows.first(where: { $0.isVisible && $0.canBecomeMain })
        else { return .cancel }
        let response = await alert.beginSheetModal(for: window)
        switch response {
        case .alertFirstButtonReturn:
            return .passphrase(field.stringValue, remember: model.supportsKeys ? remember.state == .on : nil)
        case .alertThirdButtonReturn: return .stored
        default: return .cancel
        }
    }

    static func make(_ model: AppModel, _ problem: String? = nil) -> (NSAlert, NSSecureTextField, NSButton) {
        let name = model.configName.display
        let alert = NSAlert()
        alert.messageText = String(localized: "Unlock \(name)")
        alert.informativeText = problem ?? String(localized: "It opens in a tab.\nClose the tab to lock it again.")
        alert.addButton(withTitle: String(localized: "Unlock"))
        alert.addButton(withTitle: String(localized: "Cancel")).keyEquivalent = "\u{1b}"
        if model.canUnlockWithStoredKey {
            alert.addButton(withTitle: LockedView.hasTouchID ? String(localized: "Use Touch ID") : String(localized: "Use Mac Password"))
        }
        let field = NSSecureTextField(frame: NSRect(x: 0, y: 26, width: 230, height: 24))
        field.placeholderString = String(localized: "Passphrase")
        field.setAccessibilityLabel(String(localized: "Passphrase"))
        let remember = NSButton(checkboxWithTitle: String(localized: "Remember on this computer"), target: nil, action: nil)
        remember.frame = NSRect(x: 0, y: 0, width: 230, height: 18)
        remember.state = model.remembersByDefault ? .on : .off
        let form = NSView(frame: NSRect(x: 0, y: 0, width: 230, height: model.supportsKeys ? 50 : 24))
        if model.supportsKeys { form.addSubview(remember) } else { field.frame.origin.y = 0 }
        form.addSubview(field)
        alert.accessoryView = form
        alert.window.initialFirstResponder = field
        return (alert, field, remember)
    }
}

/// In the combined view: what's missing from it, and how to get it
struct LockedConfigsBar: View {
    let locked: [AppModel]
    @Environment(ConfigsModel.self) private var configs: ConfigsModel?
    @Environment(ConfigWindows.self) private var windows: ConfigWindows?

    var body: some View {
        if let configs, let windows, let first = locked.first {
            let names = locked.map(\.configName.display).formatted(.list(type: .and))
            SlimBar(symbol: "lock.fill", text: locked.count == 1
                    ? String(localized: "\(names) is locked, so it isn't shown.")
                    : String(localized: "\(names) are locked, so they aren't shown.")) {
                if locked.count == 1 {
                    Button(String(localized: "Unlock…")) { UnlockDialog.unlock([first], configs, windows) }
                } else {
                    Menu(String(localized: "Unlock")) {
                        ForEach(locked) { model in
                            Button("\(model.configName.display)…") { UnlockDialog.unlock([model], configs, windows) }
                        }
                        Divider()
                        Button(String(localized: "All of Them…")) { UnlockDialog.unlock(locked, configs, windows) }
                    }
                    .fixedSize()
                    .clickable()
                }
            }
        }
    }
}
