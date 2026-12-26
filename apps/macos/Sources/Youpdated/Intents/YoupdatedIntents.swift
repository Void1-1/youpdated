import AppIntents
import Foundation
import YoupdatedKit

// Shortcuts actions. They run in the app's process, which macOS launches in the background
// when it isn't running; Xcode's build extracts their metadata, so they only show up in
// Shortcuts from the Xcode build.

enum IntentError: Error, CustomLocalizedStringResourceConvertible {
    case notReady
    case locked
    case message(String)

    var localizedStringResource: LocalizedStringResource {
        switch self {
        case .notReady: "Youpdated isn't running its checks yet. Open and try again."
        case .locked: "Youpdated is locked. Open and enter the passphrase."
        case .message(let text): "\(text)"
        }
    }
}

@MainActor
enum IntentSupport {
    /// Runs `body` with the default config's model once its engine is up and unlocked
    static func run<T>(_ body: @MainActor (AppModel) async throws -> T) async throws -> T {
        for _ in 0..<200 where AppDelegate.shared?.configs.hasStarted != true {
            try await Task.sleep(for: .milliseconds(100))
        }
        guard let configs = AppDelegate.shared?.configs, configs.hasStarted else { throw IntentError.notReady }
        do {
            return try await configs.awake(configs.primary, body)
        } catch let error as ConfigsModel.WakeError {
            switch error {
            case .locked: throw IntentError.locked
            case .failed(let message): throw IntentError.message(message)
            case .notReady: throw IntentError.notReady
            }
        }
    }
}

struct CheckForUpdatesIntent: AppIntent {
    static let title: LocalizedStringResource = "Check for Updates"
    static let description = IntentDescription("Checks everything Youpdated watches.")

    @MainActor
    func perform() async throws -> some IntentResult & ReturnsValue<Int> & ProvidesDialog {
        let found = try await IntentSupport.run { model in
            let before = model.unread
            await model.checkNow()
            return max(0, model.unread - before)
        }
        return .result(value: found, dialog: "\(Wording.newUpdates(found))")
    }
}

struct AddSourceIntent: AppIntent {
    static let title: LocalizedStringResource = "Add Source"
    static let description = IntentDescription("Starts watching a link or name.")

    @Parameter(title: "Link or Name")
    var value: String

    @Parameter(title: "Source", description: "Needed when the name could be more than one source.")
    var source: String?

    static var parameterSummary: some ParameterSummary {
        Summary("Watch \(\.$value)") { \.$source }
    }

    @MainActor
    func perform() async throws -> some IntentResult & ReturnsValue<String> & ProvidesDialog {
        let (name, already) = try await IntentSupport.run { model in
            guard let engine = model.engine else { throw IntentError.notReady }
            let preview: PreviewReply
            do {
                preview = try await engine.preview(value: value, source: source)
            } catch let error as EngineError where error.code == .ambiguous {
                let choices = (error.choices ?? []).formatted(.list(type: .or))
                throw IntentError.message(String(localized: "“\(value)” could be \(choices). Set Source to one of them."))
            } catch {
                throw IntentError.message(error.localizedDescription)
            }
            if preview.alreadyWatching { return (preview.display, true) }
            do {
                let added = try await engine.add(source: preview.source, entries: [preview.entry])
                await model.sources.reload()
                await model.checkNow(targets: added.targets.map(\.targetKey))
            } catch {
                throw IntentError.message(error.localizedDescription)
            }
            return (preview.display, false)
        }
        return .result(value: name, dialog: already ? "Already watching \(name)." : "Watching \(name).")
    }
}

struct UpdateEntity: AppEntity {
    static let typeDisplayRepresentation: TypeDisplayRepresentation = "Update"
    static let defaultQuery = UpdateQuery()

    let id: String
    @Property(title: "Name") var name: String
    @Property(title: "Title") var title: String
    @Property(title: "Source") var source: String
    @Property(title: "Link") var url: URL?

    init(_ item: InboxItem) {
        id = item.id
        name = item.display
        title = item.title
        source = item.label
        url = URL(string: item.url)
    }

    var displayRepresentation: DisplayRepresentation {
        DisplayRepresentation(title: "\(name)", subtitle: "\(title)")
    }
}

struct UpdateQuery: EntityQuery {
    @MainActor
    func entities(for identifiers: [String]) async throws -> [UpdateEntity] {
        try await IntentSupport.run { model in
            let wanted = Set(identifiers)
            return model.inbox.items.filter { wanted.contains($0.id) }.map(UpdateEntity.init)
        }
    }

    @MainActor
    func suggestedEntities() async throws -> [UpdateEntity] {
        try await IntentSupport.run { model in
            model.inbox.items.filter { !$0.read }.prefix(20).map(UpdateEntity.init)
        }
    }
}

struct GetUnreadUpdatesIntent: AppIntent {
    static let title: LocalizedStringResource = "Get Unread Updates"
    static let description = IntentDescription("Unopened updates, newest first.")

    @MainActor
    func perform() async throws -> some IntentResult & ReturnsValue<[UpdateEntity]> {
        let unread = try await IntentSupport.run { model in
            model.inbox.items.filter { !$0.read }.sorted { $0.date > $1.date }
        }
        return .result(value: unread.map(UpdateEntity.init))
    }
}

struct MarkAllReadIntent: AppIntent {
    static let title: LocalizedStringResource = "Mark All Updates as Read"
    static let description = IntentDescription("Mark everything in the inbox as read.")

    @MainActor
    func perform() async throws -> some IntentResult & ProvidesDialog {
        try await IntentSupport.run { model in
            model.inbox.sourceFilter = nil
            await model.inbox.markAllRead()
        }
        return .result(dialog: "Marked everything as read.")
    }
}

struct LockIntent: AppIntent {
    static let title: LocalizedStringResource = "Lock Youpdated"
    static let description = IntentDescription(
        "Hides your updates and followed sources until unlocked, and forgets the key Youpdated unlocked with.")

    @MainActor
    func perform() async throws -> some IntentResult {
        guard let configs = AppDelegate.shared?.configs else { throw IntentError.notReady }
        guard configs.canLock else {
            if configs.models.contains(where: { configs.isLocked($0) }) { return .result() }
            throw IntentError.message(String(localized: "Youpdated can only lock when its config or history is encrypted."))
        }
        await configs.lockAll()
        return .result()
    }
}

struct YoupdatedShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(
            intent: CheckForUpdatesIntent(),
            phrases: ["Check for updates with \(.applicationName)", "\(.applicationName) check now"],
            shortTitle: "Check for Updates", systemImageName: "arrow.clockwise")
        AppShortcut(
            intent: GetUnreadUpdatesIntent(),
            phrases: ["What's new in \(.applicationName)", "Get unread updates from \(.applicationName)"],
            shortTitle: "Unread Updates", systemImageName: "tray")
        AppShortcut(
            intent: MarkAllReadIntent(),
            phrases: ["Mark all \(.applicationName) updates as read"],
            shortTitle: "Mark All as Read", systemImageName: "envelope.open")
    }
}
