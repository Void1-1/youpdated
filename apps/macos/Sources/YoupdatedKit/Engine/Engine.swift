import Foundation

public enum InboxSort: String, Codable, Sendable, CaseIterable {
    case newest, priority, source, name
}

public struct ClientInfo: Codable, Sendable {
    public var name: String
    public var version: String
    public var platform: String

    public init(name: String = "Youpdated", version: String, platform: String = "macos") {
        self.name = name
        self.version = version
        self.platform = platform
    }
}

/// A config to merge
public struct MergeSource: Encodable, Sendable, Hashable {
    public var name: ConfigName
    public var passphrase: String?
    public var key: String?

    public init(name: ConfigName, passphrase: String? = nil, key: String? = nil) {
        self.name = name
        self.passphrase = passphrase
        self.key = key
    }
}

/// Where `import.preview` and `import.apply` read
public enum ImportInput: Sendable, Hashable {
    case path(String)
    case content(String, format: String)

    /// The format `content` names, from a file name; nil when it isn't one the engine reads
    public static func format(forFileName name: String) -> String? {
        let lower = name.lowercased()
        if lower == "package.json" { return "package.json" }
        if lower == "pyproject.toml" { return "pyproject.toml" }
        if lower == "brewfile" || lower.hasSuffix(".brewfile") { return "Brewfile" }
        if lower.hasSuffix(".txt") || lower.hasSuffix(".in"), lower.contains("requirements") {
            return "requirements.txt"
        }
        return nil
    }
}

/// The typed ops of contract v1
public struct Engine: Sendable {
    public let client: EngineClient

    public init(client: EngineClient) {
        self.client = client
    }

    public var events: AsyncStream<EngineEvent> { client.events }

    public func hello(_ info: ClientInfo) async throws -> HelloReply {
        try await client.call("hello", Params.Hello(client: info))
    }

    public func unlock(passphrase: String) async throws -> UnlockReply {
        try await client.call("unlock", Params.Unlock(passphrase: passphrase, key: nil))
    }

    /// With a key from `keyGet`
    public func unlock(key: String) async throws -> UnlockReply {
        try await client.call("unlock", Params.Unlock(passphrase: nil, key: key))
    }

    /// The setup's key
    public func keyGet() async throws -> KeyReply {
        try await client.call("key.get")
    }

    /// Encrypts a plain setup under a new key which the passphrase wraps; the engine stays unlocked
    public func encryptionEnable(passphrase: String) async throws -> EncryptionReply {
        try await client.call("encryption.enable", Params.Encryption(passphrase: passphrase, newPassphrase: nil))
    }

    /// A new passphrase and key
    public func encryptionChange(passphrase: String, newPassphrase: String) async throws -> EncryptionReply {
        try await client.call("encryption.change", Params.Encryption(passphrase: passphrase, newPassphrase: newPassphrase))
    }

    /// Writes the setup back in plain text
    public func encryptionDisable(passphrase: String) async throws -> EncryptionReply {
        try await client.call("encryption.disable", Params.Encryption(passphrase: passphrase, newPassphrase: nil))
    }

    /// Forgets the key and passphrase until `unlock`
    public func lock() async throws -> LockReply {
        try await client.call("lock")
    }

    public func status() async throws -> StatusReply {
        try await client.call("status")
    }

    public func check(sources: [String]? = nil, targets: [TargetKey]? = nil, notify: Bool? = nil) async throws -> CheckReply {
        try await client.call("check", Params.Check(sources: sources, targets: targets, notify: notify))
    }

    public func inboxList(
        unread: Bool? = nil, source: String? = nil, target: TargetKey? = nil,
        sort: InboxSort? = nil, limit: Int? = nil, cursor: String? = nil
    ) async throws -> InboxPage {
        try await client.call(
            "inbox.list",
            Params.InboxList(unread: unread, source: source, target: target, sort: sort, limit: limit, cursor: cursor)
        )
    }

    public func markRead(_ read: Bool, ids: [String]) async throws -> MarkReply {
        try await client.call("inbox.mark", Params.Mark(read: read, ids: ids, all: nil, source: nil))
    }

    public func markAll(read: Bool, source: String? = nil) async throws -> MarkReply {
        try await client.call("inbox.mark", Params.Mark(read: read, ids: nil, all: true, source: source))
    }

    /// Only when `hello.ops` has `inbox.delete`
    public func deleteItems(ids: [String]) async throws -> DeleteReply {
        try await client.call("inbox.delete", Params.Delete(ids: ids))
    }

    public func upcoming() async throws -> UpcomingReply {
        try await client.call("upcoming.list")
    }

    public func snooze(ids: [String], minutes: Int = 60) async throws -> SnoozeReply {
        try await client.call("inbox.snooze", Params.Snooze(ids: ids, minutes: minutes))
    }

    public func targets() async throws -> TargetsReply {
        try await client.call("targets.list")
    }

    /// Without `retry`, a connection that fails isn't tried again. Like `wait`, only when `hello.ops` has `pending.add`
    public func preview(value: String, source: String? = nil, retry: Bool = true) async throws -> PreviewReply {
        try await client.call("targets.preview", Params.Preview(value: value, source: source, retry: retry ? nil : false))
    }

    /// `installed` is the version you have of the one entry, written with it
    public func add(source: String, entries: [String], installed: String? = nil) async throws -> AddReply {
        try await client.call("targets.add", Params.Add(source: source, entries: entries, installed: installed))
    }

    public func remove(source: String, key: String, wipe: Bool) async throws -> RemoveReply {
        try await client.call("targets.remove", Params.Remove(source: source, key: key, wipe: wipe ? true : nil))
    }

    /// The additions made without a connection. Only when `hello.ops` has `pending.add`
    public func pending() async throws -> PendingReply {
        try await client.call("pending.list")
    }

    public func addPending(
        value: String, source: String?, priority: Priority, installed: String?
    ) async throws -> PendingReply {
        try await client.call(
            "pending.add", Params.AddPending(value: value, source: source, priority: priority, installed: installed))
    }

    /// nil for all of them
    public func removePending(ids: [String]?) async throws -> PendingReply {
        try await client.call("pending.remove", Params.RemovePending(ids: ids))
    }

    /// Looks one up and adds it
    public func resolvePending(_ id: String) async throws -> PendingResolveReply {
        try await client.call("pending.resolve", Params.ResolvePending(item: id))
    }

    public func importPreview(_ input: ImportInput) async throws -> ImportPreviewReply {
        try await client.call("import.preview", Params.Import(input))
    }

    public func importApply(_ input: ImportInput) async throws -> ImportApplyReply {
        try await client.call("import.apply", Params.Import(input))
    }

    public func settings() async throws -> Settings {
        let reply: SettingsReply = try await client.call("settings.get")
        return reply.settings
    }

    public func setSettings(_ patch: SettingsPatch) async throws -> Settings {
        let reply: SettingsReply = try await client.call("settings.set", Params.SetSettings(settings: patch))
        return reply.settings
    }

    /// Only when `hello.ops` has `privacy.get`
    public func privacy() async throws -> Privacy {
        let reply: PrivacyReply = try await client.call("privacy.get")
        return reply.privacy
    }

    /// `proxy: .some(nil)` stops using one. A new proxy that can't be reached is `proxyUnreachable`.
    /// A change that needs `user_agent: youpdated` confirmed is `userAgentUnconfirmed` without `confirmUserAgent`
    public func setPrivacy(
        proxy: String?? = nil, fastMode: Bool? = nil, confirmUserAgent: Bool = false
    ) async throws -> Privacy {
        let reply: PrivacyReply = try await client.call(
            "privacy.set",
            Params.SetPrivacy(proxy: proxy, fastMode: fastMode, confirmUserAgent: confirmUserAgent ? true : nil))
        return reply.privacy
    }

    /// Only when `hello.ops` has `notify.get`
    public func notify() async throws -> Notify {
        let reply: NotifyReply = try await client.call("notify.get")
        return reply.notify
    }

    public func setNotify(webhooks: [Webhook]? = nil, command: NotifyCommand?? = nil) async throws -> Notify {
        let reply: NotifyReply = try await client.call(
            "notify.set", Params.SetNotify(webhooks: webhooks, command: command))
        return reply.notify
    }

    /// Sends an example update to an endpoint, with its rules
    public func testNotify(webhook: Webhook) async throws {
        let _: EmptyReply = try await client.call("notify.test", Params.TestNotify(webhook: webhook, command: nil))
    }

    public func testNotify(command: NotifyCommand) async throws {
        let _: EmptyReply = try await client.call("notify.test", Params.TestNotify(webhook: nil, command: command))
    }

    public func setPriority(_ priority: Priority, source: String, key: String) async throws -> Priority {
        let reply: PriorityReply = try await client.call(
            "priority.set", Params.SetPriority(source: source, key: key, priority: priority))
        return reply.priority
    }

    /// The entry's `installed:` version, or none for nil. Only when `hello.ops` has `installed.set`
    public func setInstalled(_ version: String?, source: String, key: String) async throws -> InstalledReply {
        try await client.call("installed.set", Params.SetInstalled(source: source, key: key, version: version))
    }

    /// Only when `hello.ops` has `filters.get`
    public func filters(source: String, key: String) async throws -> Filters {
        try await client.call("filters.get", Params.Icon(source: source, key: key))
    }

    public func setFilters(
        source: String, key: String, match: [String], skipPrereleases: Bool, skipTags: [String]? = nil,
        bump: Bump, min: String?
    ) async throws -> Filters {
        try await client.call(
            "filters.set",
            Params.SetFilters(
                source: source, key: key, match: match, skipPrereleases: skipPrereleases, skipTags: skipTags,
                bump: bump, min: min))
    }

    public func previewFilters(
        source: String, key: String, match: [String]? = nil, skipPrereleases: Bool? = nil,
        bump: Bump? = nil, min: String? = nil, refresh: Bool? = nil
    ) async throws -> FiltersPreview {
        try await client.call(
            "filters.preview",
            Params.PreviewFilters(
                source: source, key: key, match: match, skipPrereleases: skipPrereleases, bump: bump,
                min: min, refresh: refresh))
    }

    public func problems() async throws -> ProblemsReply {
        try await client.call("problems.list")
    }

    /// With `wait`, it stays held when no webhook it goes to can be connected to
    public func sendDigest(wait: Bool = false) async throws -> DigestReply {
        try await client.call("digest.send", Params.Digest(wait: wait ? true : nil))
    }

    public func writeSnapshot(to path: String) async throws -> SnapshotReply {
        try await client.call("snapshot.write", Params.Snapshot(path: path))
    }

    public func initConfig(selfWatch: Bool? = nil) async throws -> ConfigInitReply {
        try await client.call("config.init", Params.ConfigInit(selfWatch: selfWatch))
    }

    /// Every named config. Like the other `configs.*` ops, only when `hello.ops` has it
    public func configs() async throws -> ConfigsReply {
        try await client.call("configs.list")
    }

    public func setDefaultConfig(_ name: ConfigName) async throws -> DefaultConfigReply {
        try await client.call("configs.set_default", Params.ConfigNamed(name: name))
    }

    public func renameConfig(_ old: ConfigName, to new: ConfigName) async throws -> RenameConfigReply {
        try await client.call("configs.rename", Params.RenameConfig(from: old, to: new))
    }

    public func removeConfig(_ name: ConfigName) async throws -> RemoveConfigReply {
        try await client.call("configs.remove", Params.ConfigNamed(name: name))
    }

    public func mergeConfigs(
        _ sources: [MergeSource], delete: Bool = false, test: Bool = false, allowPlaintext: Bool = false
    ) async throws -> MergeReply {
        try await client.call(
            "configs.merge",
            Params.MergeConfigs(from: sources, delete: delete, test: test, allowPlaintext: allowPlaintext))
    }

    /// Only when `hello.ops` has `icon.get`
    public func icon(source: String, key: String) async throws -> IconReply.Image? {
        let reply: IconReply = try await client.call("icon.get", Params.Icon(source: source, key: key))
        return reply.icon
    }

    /// A contributor's GitHub picture
    public func avatar(github: String) async throws -> IconReply.Image? {
        let reply: IconReply = try await client.call("avatar.get", Params.Avatar(github: github))
        return reply.icon
    }

    /// An apps' release with its notes. Only when `hello.ops` has `app.release`
    public func appRelease(tag: String) async throws -> AppRelease {
        let reply: AppReleaseReply = try await client.call("app.release", Params.AppRelease(tag: tag))
        return reply.release
    }

    public func shutdown() async throws {
        let _: EmptyReply = try await client.call("shutdown")
    }
}

/// Request params. nil fields excluded
enum Params {
    struct Hello: Encodable, Sendable { let client: ClientInfo }
    struct AppRelease: Encodable, Sendable { let tag: String }
    struct Unlock: Encodable, Sendable {
        let passphrase: String?
        let key: String?
    }
    struct Encryption: Encodable, Sendable {
        let passphrase: String
        let newPassphrase: String?
    }
    struct Check: Encodable, Sendable {
        let sources: [String]?
        let targets: [TargetKey]?
        let notify: Bool?
    }
    struct InboxList: Encodable, Sendable {
        let unread: Bool?
        let source: String?
        let target: TargetKey?
        let sort: InboxSort?
        let limit: Int?
        let cursor: String?
    }
    struct Mark: Encodable, Sendable {
        let read: Bool
        let ids: [String]?
        let all: Bool?
        let source: String?
    }
    struct Delete: Encodable, Sendable { let ids: [String] }
    struct Snooze: Encodable, Sendable {
        let ids: [String]
        let minutes: Int
    }
    struct Preview: Encodable, Sendable {
        let value: String
        let source: String?
        var retry: Bool? = nil
    }
    struct Digest: Encodable, Sendable { let wait: Bool? }
    struct AddPending: Encodable, Sendable {
        let value: String
        let source: String?
        let priority: Priority
        let installed: String?
    }
    struct RemovePending: Encodable, Sendable { let ids: [String]? }
    struct ResolvePending: Encodable, Sendable { let item: String }
    struct Add: Encodable, Sendable {
        let source: String
        let entries: [String]
        /// Left out when nil: an engine before it refuses a param it doesn't know
        var installed: String? = nil
    }
    struct Remove: Encodable, Sendable {
        let source: String
        let key: String
        let wipe: Bool?
    }
    struct Import: Encodable, Sendable {
        let path: String?
        let content: String?
        let format: String?

        init(_ input: ImportInput) {
            switch input {
            case .path(let path):
                (self.path, content, format) = (path, nil, nil)
            case .content(let content, let format):
                (path, self.content, self.format) = (nil, content, format)
            }
        }
    }
    struct SetSettings: Encodable, Sendable { let settings: SettingsPatch }
    struct SetPrivacy: Encodable, Sendable {
        let proxy: String??
        let fastMode: Bool?
        let confirmUserAgent: Bool?

        enum CodingKeys: String, CodingKey { case proxy, fastMode, confirmUserAgent }

        func encode(to encoder: Encoder) throws {
            var container = encoder.container(keyedBy: CodingKeys.self)
            if let proxy { try container.encode(proxy, forKey: .proxy) }
            try container.encodeIfPresent(fastMode, forKey: .fastMode)
            try container.encodeIfPresent(confirmUserAgent, forKey: .confirmUserAgent)
        }
    }
    struct SetNotify: Encodable, Sendable {
        let webhooks: [Webhook]?
        let command: NotifyCommand??

        enum CodingKeys: String, CodingKey { case webhooks, command }

        func encode(to encoder: Encoder) throws {
            var container = encoder.container(keyedBy: CodingKeys.self)
            try container.encodeIfPresent(webhooks, forKey: .webhooks)
            if let command { try container.encode(command, forKey: .command) }
        }
    }
    struct TestNotify: Encodable, Sendable {
        let webhook: Webhook?
        let command: NotifyCommand?
    }
    struct SetPriority: Encodable, Sendable {
        let source: String
        let key: String
        let priority: Priority
    }
    struct SetInstalled: Encodable, Sendable {
        let source: String
        let key: String
        let version: String?

        // `version` is required, null included
        func encode(to encoder: Encoder) throws {
            var container = encoder.container(keyedBy: CodingKeys.self)
            try container.encode(source, forKey: .source)
            try container.encode(key, forKey: .key)
            try container.encode(version, forKey: .version)
        }

        enum CodingKeys: String, CodingKey { case source, key, version }
    }
    struct SetFilters: Encodable, Sendable {
        let source: String
        let key: String
        let match: [String]
        let skipPrereleases: Bool
        let skipTags: [String]?
        let bump: Bump
        let min: String?
    }
    struct PreviewFilters: Encodable, Sendable {
        let source: String
        let key: String
        let match: [String]?
        let skipPrereleases: Bool?
        let bump: Bump?
        let min: String?
        let refresh: Bool?
    }
    struct Snapshot: Encodable, Sendable { let path: String }
    struct Icon: Encodable, Sendable {
        let source: String
        let key: String
    }
    struct Avatar: Encodable, Sendable { let github: String }
    struct ConfigInit: Encodable, Sendable { let selfWatch: Bool? }
    struct ConfigNamed: Encodable, Sendable { let name: ConfigName }
    struct RenameConfig: Encodable, Sendable {
        let from: ConfigName
        let to: ConfigName
    }
    struct MergeConfigs: Encodable, Sendable {
        let from: [MergeSource]
        let delete: Bool
        let test: Bool
        let allowPlaintext: Bool
    }
}
