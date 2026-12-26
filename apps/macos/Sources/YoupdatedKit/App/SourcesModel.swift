import Foundation
import Observation

/// Paste a link or name -> open preview -> (pick a source) -> add -> check it
public enum AddFlow: Hashable, Sendable {
    case idle
    case previewing(String)
    /// More than one source could apply
    case choosing(String, choices: [String])
    case ready(String, PreviewReply)
    case adding(String, PreviewReply)
    case unplaced(String)
    case added([TargetRef])
    case failed(String, message: String)

    public var value: String? {
        switch self {
        case .idle, .added: nil
        case .previewing(let value), .choosing(let value, _), .ready(let value, _),
             .adding(let value, _), .unplaced(let value), .failed(let value, _): value
        }
    }

    public var isBusy: Bool {
        switch self {
        case .previewing, .adding: true
        default: false
        }
    }
}

/// Import a package.json, requirements.txt, pyproject.toml, or Brewfile: preview, then confirm
public enum ImportFlow: Hashable, Sendable {
    case idle
    case previewing(ImportInput)
    case ready(ImportInput, ImportPreviewReply)
    case applying(ImportInput, ImportPreviewReply)
    case done(ImportApplyReply.Summary)
    case failed(String)
}

extension ImportApplyReply {
    public struct Summary: Hashable, Sendable {
        public var added: Int
        public var skipped: Int
    }

    public var summary: Summary {
        Summary(added: added.reduce(0) { $0 + $1.entries.count }, skipped: skipped.count)
    }
}

@MainActor
@Observable
public final class SourcesModel {
    /// Youpdated's own entry, then by name
    public private(set) var targets: [Target] = []
    public private(set) var loaded = false
    public private(set) var add: AddFlow = .idle
    public private(set) var importing: ImportFlow = .idle
    /// Additions made without a connection, oldest first
    public private(set) var pending: [PendingItem] = []
    public private(set) var resolving: String?
    /// When each was last looked up
    @ObservationIgnored private var tried: [String: Int] = [:]
    @ObservationIgnored private var tries = 0
    @ObservationIgnored var lookupFailed = false

    weak var app: AppModel?

    init() {}

    public var selfTarget: Target? { targets.first(where: \.starred) }

    public func reload() async {
        guard let engine = app?.engine else { return }
        do {
            let targets = Self.ordered(try await engine.targets().targets)
            // locked while this was loading
            if app?.needsPassphrase == true { return }
            self.targets = targets
            loaded = true
        } catch {
            app?.report(error, doing: String(localized: "Couldn't load what Youpdated watches."))
        }
    }

    public nonisolated static func ordered(_ targets: [Target]) -> [Target] {
        targets.sorted { a, b in
            if a.starred != b.starred { return a.starred }
            let order = a.display.localizedStandardCompare(b.display)
            if order != .orderedSame { return order == .orderedAscending }
            return (a.source, a.key) < (b.source, b.key)
        }
    }

    public func preview(_ value: String, source: String? = nil) async {
        let value = value.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !value.isEmpty, let engine = app?.engine else { return }
        add = .previewing(value)
        do {
            let retry = !canAddPending || (app?.connection == .online && !lookupFailed)
            let reply = try await engine.preview(value: value, source: source, retry: retry)
            lookupFailed = reply.unreachable == true
            guard add == .previewing(value) else { return }
            add = .ready(value, reply)
        } catch let error as EngineError where error.code == .ambiguous {
            add = .choosing(value, choices: error.choices ?? [])
        } catch let error as EngineError where error.code == .unreachable && canAddPending {
            lookupFailed = true
            guard add == .previewing(value) else { return }
            add = .unplaced(value)
        } catch {
            add = .failed(value, message: Self.message(for: error))
        }
    }

    /// After `.choosing`: preview again as the source the user picked
    public func choose(source: String) async {
        guard case .choosing(let value, _) = add else { return }
        await preview(value, source: source)
    }

    /// `installed` is the version you have, written with the entry; nil or blank for none
    public func confirmAdd(priority: Priority = .normal, installed: String? = nil) async {
        if case .unplaced(let value) = add {
            return await addLater(value, as: value, source: nil, priority: priority, installed: installed)
        }
        if case .ready(let value, let preview) = add, preview.unreachable == true, canAddPending {
            return await addLater(value, as: preview.entry, source: preview.source, priority: priority, installed: installed)
        }
        guard case .ready(let value, let preview) = add, let engine = app?.engine else { return }
        add = .adding(value, preview)
        let installed = installed?.trimmingCharacters(in: .whitespaces)
        do {
            let reply = try await engine.add(
                source: preview.source, entries: [preview.entry], installed: installed?.isEmpty == false ? installed : nil)
            add = .added(reply.targets)
            if priority != .normal {
                for target in reply.targets {
                    _ = try? await engine.setPriority(priority, source: target.source, key: target.key)
                }
            }
            await reload()
            // a new target's first check records a baseline; its newest item shows as read
            await app?.checkNow(targets: reply.targets.map(\.targetKey))
        } catch {
            add = .failed(value, message: Self.message(for: error))
        }
    }

    /// The engine keeps additions made without a connection
    public var canAddPending: Bool { app?.hello?.ops.contains("pending.add") == true }

    private func addLater(
        _ typed: String, as value: String, source: String?, priority: Priority, installed: String?
    ) async {
        guard let engine = app?.engine else { return }
        let installed = installed?.trimmingCharacters(in: .whitespaces)
        do {
            pending = try await engine.addPending(
                value: value, source: source, priority: priority, installed: installed?.isEmpty == false ? installed : nil
            ).items
            add = .added([])
            app?.pendingAdded()
        } catch {
            add = .failed(typed, message: Self.message(for: error))
        }
    }

    public func reloadPending() async {
        guard canAddPending, let engine = app?.engine else { return }
        if let reply = try? await engine.pending(), app?.needsPassphrase != true { pending = reply.items }
    }
    
    func forget() {
        targets = []
        loaded = false
        pending = []
        add = .idle
        importing = .idle
    }

    public func cancelPending(_ item: PendingItem?) async {
        guard let engine = app?.engine else { return }
        do {
            pending = try await engine.removePending(ids: item.map { [$0.id] }).items
        } catch {
            app?.report(error, doing: String(localized: "Couldn't cancel the addition."))
        }
    }

    /// Additions that only need a connection; one with an error needs you
    var hasWaiting: Bool { pending.contains { $0.error == nil } }

    struct Resolved {
        var added: [TargetKey] = []
        /// Something answered
        var connected = false
        /// Some are still waiting
        var waiting = false
    }

    func resolvePending(only: PendingItem? = nil) async -> Resolved {
        var result = Resolved()
        guard resolving == nil, let engine = app?.engine else { return result }
        defer { resolving = nil }
        var queue = only.map { [$0.id] }
            ?? pending.filter { $0.error == nil }.map(\.id).sorted { tried[$0, default: 0] < tried[$1, default: 0] }
        var missed = 0
        while !queue.isEmpty, result.connected || missed < 2 {
            let id = queue.removeFirst()
            guard pending.contains(where: { $0.id == id }) else { continue }
            resolving = id
            tries += 1
            tried[id] = tries
            do {
                let reply = try await engine.resolvePending(id)
                pending = reply.items
                if reply.unreachable {
                    missed += 1
                } else {
                    result.connected = true
                    result.added += reply.targets.map(\.targetKey)
                }
            } catch let error as EngineError where error.code == .notFound {
                await reloadPending()
            } catch {
                app?.report(error, doing: String(localized: "Couldn't add what was pending."))
                break
            }
        }
        result.waiting = hasWaiting
        if result.connected { await reload() }
        return result
    }

    public func resetAdd() {
        add = .idle
    }

    public func remove(_ target: Target, wipe: Bool) async {
        guard let engine = app?.engine else { return }
        do {
            _ = try await engine.remove(source: target.source, key: target.key, wipe: wipe)
            targets.removeAll { $0.id == target.id }
        } catch {
            app?.report(error, doing: String(localized: "Couldn't stop watching \(target.display)."))
        }
        await reload()
        if wipe { await app?.inbox.reload() }
    }

    public func previewImport(_ input: ImportInput) async {
        guard let engine = app?.engine else { return }
        importing = .previewing(input)
        do {
            importing = .ready(input, try await engine.importPreview(input))
        } catch {
            importing = .failed(Self.message(for: error))
        }
    }

    public func confirmImport() async {
        guard case .ready(let input, let preview) = importing, let engine = app?.engine else { return }
        importing = .applying(input, preview)
        do {
            let reply = try await engine.importApply(input)
            importing = .done(reply.summary)
            await reload()
            if !reply.targets.isEmpty {
                await app?.checkNow(targets: reply.targets.map(\.targetKey))
            }
        } catch {
            importing = .failed(Self.message(for: error))
        }
    }

    public func importAll(_ input: ImportInput) async -> Bool {
        await previewImport(input)
        guard case .ready(_, let preview) = importing, preview.count > 0 else { return false }
        await confirmImport()
        guard case .done = importing else { return false }
        resetImport()
        return true
    }

    public func resetImport() {
        importing = .idle
    }

    /// The engine has `installed.set`
    public var canSetInstalled: Bool { app?.hello?.ops.contains("installed.set") == true }

    /// Sets the entry's `installed:` version, or removes it for nil or blank
    public func setInstalled(_ version: String?, for target: Target) async -> String? {
        guard let engine = app?.engine else { return String(localized: "Youpdated isn't running.") }
        let version = version?.trimmingCharacters(in: .whitespaces)
        do {
            let reply = try await engine.setInstalled(
                version?.isEmpty == false ? version : nil, source: target.source, key: target.key)
            if let index = targets.firstIndex(where: { $0.id == target.id }) {
                targets[index].installed = reply.installed
                targets[index].updateAvailable = reply.updateAvailable
            }
            return nil
        } catch {
            return Self.message(for: error)
        }
    }

    func priorityChanged(_ priority: Priority, for key: TargetKey) {
        if let index = targets.firstIndex(where: { $0.id == key }) {
            targets[index].priority = priority
        }
    }

    static func message(for error: Error) -> String {
        (error as? LocalizedError)?.errorDescription ?? error.localizedDescription
    }
}
