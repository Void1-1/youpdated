import Foundation

// Contract v1 types

public enum Priority: String, Codable, Sendable, CaseIterable, Comparable {
    case high, normal, low

    /// high sorts first
    var rank: Int {
        switch self {
        case .high: 0
        case .normal: 1
        case .low: 2
        }
    }

    public static func < (lhs: Priority, rhs: Priority) -> Bool { lhs.rank < rhs.rank }
}

public struct TargetKey: Codable, Sendable, Hashable {
    public var source: String
    public var key: String

    public init(source: String, key: String) {
        self.source = source
        self.key = key
    }
}

public struct TargetRef: Codable, Sendable, Hashable {
    public var source: String
    public var key: String
    public var display: String

    public init(source: String, key: String, display: String) {
        self.source = source
        self.key = key
        self.display = display
    }

    public var targetKey: TargetKey { TargetKey(source: source, key: key) }
}

public struct Target: Codable, Sendable, Hashable, Identifiable {
    public var source: String
    public var key: String
    public var display: String
    public var priority: Priority
    public var starred: Bool
    public var lastChecked: Date?
    public var lastError: String?
    public var unread: Int
    /// The newest item the engine has seen, for Following
    public var latest: Latest?
    /// The entry's `installed:` version, as written
    public var installed: String?
    /// A release later than `installed` has been seen
    public var updateAvailable: Bool
    /// Its items can have versions
    public var versioned: Bool = true
    /// What one of its items is called: "video", "post", "update"
    public var noun: String = "update"

    public struct Latest: Codable, Sendable, Hashable {
        public var version: String?
        public var title: String
        public var published: Date?
    }

    public var id: TargetKey { TargetKey(source: source, key: key) }
    public var ref: TargetRef { TargetRef(source: source, key: key, display: display) }
}

extension Target {
    enum CodingKeys: String, CodingKey {
        case source, key, display, priority, starred, lastChecked, lastError, unread, latest, installed, updateAvailable
        case versioned, noun
    }

    // An engine before installed versions sends neither
    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        source = try container.decode(String.self, forKey: .source)
        key = try container.decode(String.self, forKey: .key)
        display = try container.decode(String.self, forKey: .display)
        priority = try container.decode(Priority.self, forKey: .priority)
        starred = try container.decode(Bool.self, forKey: .starred)
        lastChecked = try container.decodeIfPresent(Date.self, forKey: .lastChecked)
        lastError = try container.decodeIfPresent(String.self, forKey: .lastError)
        unread = try container.decode(Int.self, forKey: .unread)
        latest = try container.decodeIfPresent(Latest.self, forKey: .latest)
        installed = try container.decodeIfPresent(String.self, forKey: .installed)
        updateAvailable = try container.decodeIfPresent(Bool.self, forKey: .updateAvailable) ?? false
        versioned = try container.decodeIfPresent(Bool.self, forKey: .versioned) ?? true
        noun = try container.decodeIfPresent(String.self, forKey: .noun) ?? "update"
    }
}

public struct InboxItem: Codable, Sendable, Hashable, Identifiable {
    public var id: String
    public var source: String
    /// The target's key
    public var target: String
    public var display: String
    public var title: String
    public var url: String
    public var version: String?
    public var published: Date?
    public var tags: [String]
    public var body: String?
    public var foundAt: Date
    public var read: Bool
    public var baseline: Bool
    public var priority: Priority
    public var starred: Bool
    public var snoozedUntil: Date?
    /// Its body's Add to Youpdated links, when `add_buttons` is on. Missing from older engines
    public var adds: [AddLink]?

    public var targetKey: TargetKey { TargetKey(source: source, key: target) }
    public var targetRef: TargetRef { TargetRef(source: source, key: target, display: display) }
    /// The source's label
    public var label: String { SourceLabel.label(source: source, key: target) }
    public var date: Date { published ?? foundAt }
}

/// An Add to Youpdated link in an item's body and what it would follow
public struct AddLink: Codable, Sendable, Hashable {
    public var value: String
    public var source: String?
    public var key: String?
    public var display: String

    public init(value: String, source: String? = nil, key: String? = nil, display: String? = nil) {
        self.value = value
        self.source = source
        self.key = key
        self.display = display ?? value
    }

    public var targetKey: TargetKey? {
        guard let source, let key else { return nil }
        return TargetKey(source: source, key: key)
    }
}

/// An unreleased item
/// A check reports it as new once it's out
public struct UpcomingItem: Codable, Sendable, Hashable, Identifiable {
    public var id: String
    public var source: String
    /// The target's key
    public var target: String
    public var display: String
    public var title: String
    public var url: String
    public var version: String?
    public var published: Date?
    public var due: Date?
    public var tags: [String]
    public var body: String?
    public var foundAt: Date
    public var priority: Priority
    public var starred: Bool

    public var targetKey: TargetKey { TargetKey(source: source, key: target) }
    public var targetRef: TargetRef { TargetRef(source: source, key: target, display: display) }
    /// The source's label
    public var label: String { SourceLabel.label(source: source, key: target) }
}

public struct UpcomingReply: Codable, Sendable {
    public var items: [UpcomingItem]
}

public struct PreviewItem: Codable, Sendable, Hashable {
    public var title: String
    public var url: String
    public var version: String?
    public var published: Date?
}

public struct Problem: Codable, Sendable, Hashable {
    public enum Kind: String, Codable, Sendable {
        case source, notify, config
        /// a kind this app doesn't know
        case other

        public init(from decoder: Decoder) throws {
            let raw = try decoder.singleValueContainer().decode(String.self)
            self = Kind(rawValue: raw) ?? .other
        }
    }

    public var kind: Kind
    public var source: String
    public var target: String
    public var message: String
    /// The failing target's key, for Retry
    public var key: String?

    public init(kind: Kind, source: String, target: String, message: String, key: String? = nil) {
        self.kind = kind
        self.source = source
        self.target = target
        self.message = message
        self.key = key
    }
}

public struct Alert: Codable, Sendable, Hashable {
    public enum Level: String, Codable, Sendable { case high, normal }

    public var priority: Level
    /// The target of a high priority alert; nil for combined
    public var target: TargetRef?
    public var itemIds: [String]
}

public struct Settings: Codable, Sendable, Hashable {
    public static let intervals = [1, 3, 6, 12, 24]

    public var checkIntervalHours: Int
    /// Local "HH:MM", or nil for no digest
    public var digestTime: String?
    public var osNotifications: Bool
    public var selfWatchDeclined: Bool
    public var cliNoticeShown: Bool
    /// Real icons instead of monograms
    public var showIcons: Bool
    public var addButtons: Bool?
    /// Contributors' GitHub pictures, with `showIcons`
    public var contributorIcons: Bool

    public static let defaults = Settings(
        checkIntervalHours: 6, digestTime: nil, osNotifications: true,
        selfWatchDeclined: false, cliNoticeShown: false, showIcons: false
    )

    public init(
        checkIntervalHours: Int, digestTime: String?, osNotifications: Bool,
        selfWatchDeclined: Bool, cliNoticeShown: Bool, showIcons: Bool = false, addButtons: Bool? = nil,
        contributorIcons: Bool = false
    ) {
        self.checkIntervalHours = checkIntervalHours
        self.digestTime = digestTime
        self.osNotifications = osNotifications
        self.selfWatchDeclined = selfWatchDeclined
        self.cliNoticeShown = cliNoticeShown
        self.showIcons = showIcons
        self.addButtons = addButtons
        self.contributorIcons = contributorIcons
    }

    enum CodingKeys: String, CodingKey {
        case checkIntervalHours, digestTime, osNotifications, selfWatchDeclined, cliNoticeShown, showIcons, addButtons
        case contributorIcons
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        checkIntervalHours = try container.decode(Int.self, forKey: .checkIntervalHours)
        digestTime = try container.decodeIfPresent(String.self, forKey: .digestTime)
        osNotifications = try container.decode(Bool.self, forKey: .osNotifications)
        selfWatchDeclined = try container.decode(Bool.self, forKey: .selfWatchDeclined)
        cliNoticeShown = try container.decode(Bool.self, forKey: .cliNoticeShown)
        showIcons = try container.decodeIfPresent(Bool.self, forKey: .showIcons) ?? false
        addButtons = try container.decodeIfPresent(Bool.self, forKey: .addButtons)
        contributorIcons = try container.decodeIfPresent(Bool.self, forKey: .contributorIcons) ?? false
    }

    public var checkInterval: TimeInterval { TimeInterval(checkIntervalHours) * 3600 }
}

public struct SettingsPatch: Encodable, Sendable, Equatable {
    public var checkIntervalHours: Int?
    public var digestTime: String??
    public var osNotifications: Bool?
    public var selfWatchDeclined: Bool?
    public var cliNoticeShown: Bool?
    public var showIcons: Bool?
    public var addButtons: Bool?
    public var contributorIcons: Bool?

    public init(
        checkIntervalHours: Int? = nil, digestTime: String?? = nil, osNotifications: Bool? = nil,
        selfWatchDeclined: Bool? = nil, cliNoticeShown: Bool? = nil, showIcons: Bool? = nil,
        addButtons: Bool? = nil, contributorIcons: Bool? = nil
    ) {
        self.checkIntervalHours = checkIntervalHours
        self.digestTime = digestTime
        self.osNotifications = osNotifications
        self.selfWatchDeclined = selfWatchDeclined
        self.cliNoticeShown = cliNoticeShown
        self.showIcons = showIcons
        self.addButtons = addButtons
        self.contributorIcons = contributorIcons
    }

    enum CodingKeys: String, CodingKey {
        case checkIntervalHours, digestTime, osNotifications, selfWatchDeclined, cliNoticeShown, showIcons, addButtons
        case contributorIcons
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encodeIfPresent(checkIntervalHours, forKey: .checkIntervalHours)
        if let digestTime {
            try container.encode(digestTime, forKey: .digestTime)
        }
        try container.encodeIfPresent(osNotifications, forKey: .osNotifications)
        try container.encodeIfPresent(selfWatchDeclined, forKey: .selfWatchDeclined)
        try container.encodeIfPresent(cliNoticeShown, forKey: .cliNoticeShown)
        try container.encodeIfPresent(showIcons, forKey: .showIcons)
        try container.encodeIfPresent(addButtons, forKey: .addButtons)
        try container.encodeIfPresent(contributorIcons, forKey: .contributorIcons)
    }
}

public struct SourceEntries: Codable, Sendable, Hashable {
    public var source: String
    public var entries: [String]
}

public struct Skipped: Codable, Sendable, Hashable {
    public var what: String
    public var why: String
}

public struct Encrypted: Codable, Sendable, Hashable {
    public var config: Bool
    public var history: Bool

    public var any: Bool { config || history }
}

public struct HelloReply: Codable, Sendable {
    public var engine: String
    public var contract: Int
    public var ops: [String]
    public var commit: String?
    public var encryption: Bool
}

public struct UnlockReply: Codable, Sendable {
    public var encrypted: Encrypted
}

public struct KeyReply: Codable, Sendable {
    public var key: String?
    public var keyId: String?
}

/// `encryption.enable`, `.change`, and `.disable`
public struct EncryptionReply: Codable, Sendable {
    public var encrypted: Encrypted
}

/// A named config, from `configs.list`
public struct ConfigInfo: Codable, Sendable, Hashable {
    public var name: String
    public var exists: Bool
    public var encrypted: Bool
    public var `default`: Bool
    public var configPath: String
    public var historyPath: String
    /// Why it doesn't load
    public var error: String?
}

public struct ConfigsReply: Codable, Sendable {
    public var configs: [ConfigInfo]
    /// Also set when there's no config with that name, see `defaultError`
    public var `default`: String?
    public var defaultError: String?
}

public struct DefaultConfigReply: Codable, Sendable {
    public var `default`: String
}

public struct RenameConfigReply: Codable, Sendable {
    public var name: String
}

public struct RemoveConfigReply: Codable, Sendable {
    public var removed: String
}

public struct MergedEntry: Codable, Sendable, Hashable {
    public var source: String
    public var entry: String
}

/// What `configs.merge` did with a config
public struct MergedConfig: Codable, Sendable, Hashable {
    public var name: String
    public var added: [MergedEntry]
    public var skipped: [MergedEntry]
    public var settings: [String]
    public var plaintext: Bool
    public var proxy: Bool
    public var deleted: Bool
    public var deleteError: String?
}

public struct MergeReply: Codable, Sendable {
    public var merged: [MergedConfig]
}

public struct LockReply: Codable, Sendable {
    public var locked: Bool
}

public struct StatusReply: Codable, Sendable {
    public enum RunBy: String, Codable, Sendable {
        case app, cli
        /// a value this app doesn't know
        case other

        public init(from decoder: Decoder) throws {
            let raw = try decoder.singleValueContainer().decode(String.self)
            self = RunBy(rawValue: raw) ?? .other
        }
    }
    public enum SelfWatch: String, Codable, Sendable { case watching, declined, absent }
    /// `user_agent: youpdated` on an encrypted, proxied setup
    public enum NamedUserAgent: String, Codable, Sendable { case unconfirmed, confirmed }

    public struct Counts: Codable, Sendable, Hashable {
        public var targets: Int
        public var unread: Int
        public var problems: Int
    }

    public var locked: Bool
    public var encrypted: Encrypted
    public var configPath: String?
    public var configExists: Bool
    public var configError: String?
    public var historyPath: String
    public var lastRun: Date?
    public var lastRunBy: RunBy?
    /// `hello`'s client name for the client whose check ran last, when `lastRunBy` is `app`. Missing from older engines
    public var lastRunClient: String?
    public var selfWatch: SelfWatch?
    public var counts: Counts?
    public var namedUserAgent: NamedUserAgent?
}

public struct CheckReply: Codable, Sendable {
    public var checkedAt: Date
    public var unreachable: Bool?
    public var new: Int
    public var items: [InboxItem]
    public var baselined: [TargetRef]
    public var errors: [Problem]
    public var warnings: [String]
    public var notifyFailures: [Problem]
    public var alerts: [Alert]
    public var held: Int
    public var unread: Int
}

public struct InboxPage: Codable, Sendable {
    public var items: [InboxItem]
    public var cursor: String?
    public var total: Int
    public var unread: Int
}

public struct DeleteReply: Codable, Sendable {
    public var deleted: Int
    public var unread: Int
}

public struct MarkReply: Codable, Sendable {
    public var changed: Int
    public var unread: Int
}

public struct SnoozeReply: Codable, Sendable {
    public var until: Date
}

public struct TargetsReply: Codable, Sendable {
    public var targets: [Target]
}

public struct PreviewReply: Codable, Sendable, Hashable {
    public var source: String
    public var entry: String
    public var key: String
    public var display: String
    public var alreadyWatching: Bool
    public var newest: PreviewItem?
    public var fetchError: String?
    /// The fetch's connection failed. Missing from older engines
    public var unreachable: Bool?
    /// Its items can have versions
    public var versioned: Bool?
}

/// An addition made without a connection
public struct PendingItem: Codable, Sendable, Hashable, Identifiable {
    public var id: String
    public var value: String
    /// nil when only looking it up can tell
    public var source: String?
    public var display: String
    public var priority: Priority
    public var installed: String?
    public var addedAt: Date
    /// Why it wasn't added when it was looked up
    public var error: String?
}

public struct PendingReply: Codable, Sendable {
    public var items: [PendingItem]
}

public struct PendingResolveReply: Codable, Sendable {
    public var targets: [TargetRef]
    public var unreachable: Bool
    public var items: [PendingItem]
}

public struct AddReply: Codable, Sendable {
    public var section: String
    public var added: [String]
    public var skipped: [String]
    public var targets: [TargetRef]
}

public struct RemoveReply: Codable, Sendable {
    public struct Wiped: Codable, Sendable, Hashable {
        public var seen: Int
        public var validators: Int
        public var inbox: Int
    }

    public var removed: [String]
    public var wiped: Wiped?
}

public struct ImportPreviewReply: Codable, Sendable, Hashable {
    public var add: [SourceEntries]
    public var already: [SourceEntries]
    public var skipped: [Skipped]
    public var warnings: [String]

    public var count: Int { add.reduce(0) { $0 + $1.entries.count } }
}

public struct ImportApplyReply: Codable, Sendable {
    public var added: [SourceEntries]
    public var skipped: [Skipped]
    public var warnings: [String]
    public var targets: [TargetRef]
}

public struct SettingsReply: Codable, Sendable {
    public var settings: Settings
}

/// `settings.privacy`
public struct Privacy: Codable, Sendable, Hashable {
    public var proxy: String?
    public var fastMode: Bool
    /// "rotate", "youpdated", or a fixed user agent
    public var userAgent: String
    /// [min, max] seconds between requests to a site
    public var jitter: [Double]
    public var concurrency: Int
    public var timeout: Double

    public init(
        proxy: String? = nil, fastMode: Bool = false, userAgent: String = "rotate",
        jitter: [Double] = [0.5, 3.0], concurrency: Int = 4, timeout: Double = 20
    ) {
        self.proxy = proxy
        self.fastMode = fastMode
        self.userAgent = userAgent
        self.jitter = jitter
        self.concurrency = concurrency
        self.timeout = timeout
    }
}

public struct PrivacyReply: Codable, Sendable {
    public var privacy: Privacy
}

/// `settings.notify.webhooks` formats
public enum WebhookFormat: String, Codable, Sendable, CaseIterable {
    case json, discord, slack, ntfy
}

public struct Header: Codable, Sendable, Hashable {
    public var name: String
    public var value: String

    public init(name: String, value: String) {
        self.name = name
        self.value = value
    }
}

/// A `settings.notify.webhooks` entry
public struct Webhook: Codable, Sendable, Hashable {
    public var url: String
    /// A `WebhookFormat` as a string for formats newer than this app; nil is
    /// Automatic, guessed from the URL
    public var format: String?
    /// The format the engine sends as, from replies only
    public var sendsAs: String?
    public var headers: [Header]
    /// The lowest target priority it gets
    public var priority: Priority
    /// Holds normal items while a digest time is set
    public var digest: Bool
    /// Each update says the target's installed version
    public var showInstalled: Bool

    public init(
        url: String, format: String? = nil, sendsAs: String? = nil, headers: [Header] = [],
        priority: Priority = .normal, digest: Bool = true, showInstalled: Bool = true
    ) {
        self.url = url
        self.format = format
        self.sendsAs = sendsAs
        self.headers = headers
        self.priority = priority
        self.digest = digest
        self.showInstalled = showInstalled
    }

    private enum CodingKeys: String, CodingKey { case url, format, sendsAs, headers, priority, digest, showInstalled }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        url = try container.decode(String.self, forKey: .url)
        format = try container.decodeIfPresent(String.self, forKey: .format)
        sendsAs = try container.decodeIfPresent(String.self, forKey: .sendsAs)
        headers = try container.decode([Header].self, forKey: .headers)
        priority = try container.decode(Priority.self, forKey: .priority)
        digest = try container.decode(Bool.self, forKey: .digest)
        showInstalled = try container.decodeIfPresent(Bool.self, forKey: .showInstalled) ?? true
    }

    /// A `WebhookInput`
    public func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(url, forKey: .url)
        try container.encodeIfPresent(format, forKey: .format)
        try container.encode(headers, forKey: .headers)
        try container.encode(priority, forKey: .priority)
        try container.encode(digest, forKey: .digest)
        if !showInstalled {
            try container.encode(false, forKey: .showInstalled)
        }
    }

    public static func isValidURL(_ url: String) -> Bool {
        guard let parts = URLComponents(string: url.trimmingCharacters(in: .whitespacesAndNewlines)),
              let scheme = parts.scheme?.lowercased(), scheme == "http" || scheme == "https",
              let host = parts.host, !host.isEmpty
        else { return false }
        return true
    }
}

/// `settings.notify.command`
public struct NotifyCommand: Codable, Sendable, Hashable {
    public var run: String
    public var priority: Priority
    public var digest: Bool

    public init(run: String, priority: Priority = .normal, digest: Bool = true) {
        self.run = run
        self.priority = priority
        self.digest = digest
    }
}

/// `settings.notify`
public struct Notify: Codable, Sendable, Hashable {
    public var webhooks: [Webhook]
    public var command: NotifyCommand?
    /// Seconds a command may run
    public var timeout: Double

    public init(webhooks: [Webhook] = [], command: NotifyCommand? = nil, timeout: Double = 30) {
        self.webhooks = webhooks
        self.command = command
        self.timeout = timeout
    }
}

public struct NotifyReply: Codable, Sendable {
    public var notify: Notify
}

public struct PriorityReply: Codable, Sendable {
    public var priority: Priority
}

public struct InstalledReply: Codable, Sendable, Equatable {
    public var installed: String?
    public var updateAvailable: Bool
}

/// `versions: {bump:}`: `any` reports every version
public enum Bump: String, Codable, Sendable, CaseIterable {
    case any, patch, minor, major
}

/// The rules for a followed item: `filters.get` and `filters.set`
public struct Filters: Codable, Sendable, Hashable {
    /// Globs; empty keeps every version
    public var match: [String]
    public var skipPrereleases: Bool
    /// The config skips them for the whole source
    public var skipPrereleasesInherited: Bool
    /// Tags of its items the source offers to skip, each a toggle
    public var skipTags: [SkipTag] = []
    public var bump: Bump
    public var min: String?
    public var editable: Bool
    /// Why it isn't editable
    public var reason: String?

    /// A tag the sheet offers to skip
    public struct SkipTag: Codable, Sendable, Hashable, Identifiable {
        public var tag: String
        public var skipped: Bool
        /// The config skips it for the whole source
        public var inherited: Bool

        public var id: String { tag }
    }
}

extension Filters {
    enum CodingKeys: String, CodingKey {
        case match, skipPrereleases, skipPrereleasesInherited, skipTags, bump, min, editable, reason
    }

    public init(from decoder: any Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        match = try container.decode([String].self, forKey: .match)
        skipPrereleases = try container.decode(Bool.self, forKey: .skipPrereleases)
        skipPrereleasesInherited = try container.decode(Bool.self, forKey: .skipPrereleasesInherited)
        skipTags = try container.decodeIfPresent([SkipTag].self, forKey: .skipTags) ?? []
        bump = try container.decode(Bump.self, forKey: .bump)
        min = try container.decodeIfPresent(String.self, forKey: .min)
        editable = try container.decode(Bool.self, forKey: .editable)
        reason = try container.decodeIfPresent(String.self, forKey: .reason)
    }
}

/// What rules would keep of the versions a source lists now: `filters.preview`
public struct FiltersPreview: Codable, Sendable, Hashable {
    public struct Version: Codable, Sendable, Hashable {
        public var version: String
        public var prerelease: Bool
        public var kept: Bool
    }

    public struct Pattern: Codable, Sendable, Hashable, Identifiable {
        public var pattern: String
        public var label: String
        public var count: Int

        public var id: String { pattern }
    }

    /// Newest first
    public var versions: [Version]
    public var kept: Int
    public var patterns: [Pattern]
    public var fetchError: String?
}

public struct ProblemsReply: Codable, Sendable {
    public var problems: [Problem]
    public var checkedAt: Date?
}

public struct DigestReply: Codable, Sendable {
    /// No webhook could be connected to, and it's all still held. Missing from older engines
    public var unreachable: Bool?
    public var items: [InboxItem]
    public var alerts: [Alert]
    public var notifyFailures: [Problem]
}

public struct SnapshotReply: Codable, Sendable {
    public var path: String
    public var redacted: Bool
    public var items: Int
}

public struct ConfigInitReply: Codable, Sendable {
    public var configPath: String
    public var created: Bool
    public var selfWatchAdded: Bool
}

public struct EmptyReply: Codable, Sendable {}

/// `app.release`
public struct AppRelease: Codable, Sendable, Hashable {
    public struct Asset: Codable, Sendable, Hashable {
        public var name: String
        public var url: String
        public var size: Int?
        public var sha256: String?

        public init(name: String, url: String, size: Int?, sha256: String?) {
            self.name = name
            self.url = url
            self.size = size
            self.sha256 = sha256
        }
    }

    public var tag: String
    public var name: String
    public var notes: String?
    public var url: String?
    public var published: Date?
    public var prerelease: Bool
    public var assets: [Asset]

    public init(
        tag: String, name: String, notes: String?, url: String?, published: Date?, prerelease: Bool, assets: [Asset]
    ) {
        self.tag = tag
        self.name = name
        self.notes = notes
        self.url = url
        self.published = published
        self.prerelease = prerelease
        self.assets = assets
    }
}

public struct AppReleaseReply: Codable, Sendable {
    public var release: AppRelease
}

public struct IconReply: Codable, Sendable {
    public struct Image: Codable, Sendable, Hashable {
        public var mime: String
        /// base64
        public var data: Data
    }

    public var icon: Image?
}

public struct ProgressEvent: Codable, Sendable, Hashable {
    public var done: Int
    public var of: Int
    public var target: TargetRef?
    public var failed: Bool?
}

public struct IconEvent: Codable, Sendable, Hashable {
    public var target: TargetKey?

    public var keys: [TargetKey] { target.map { [$0] } ?? [] }
}

public enum EngineEvent: Sendable, Hashable {
    case progress(ProgressEvent)
    case icon([TargetKey])
    /// an event kind this app doesn't know; 1.x may add them
    case unknown(String)
}

public struct EngineError: Error, Sendable, Hashable, Codable, LocalizedError {
    public enum Code: Sendable, Hashable {
        case badRequest, unknownOp, locked, wrongPassphrase, staleKey, encryptionUnavailable, noConfig
        case configError, historyBusy, busy, ambiguous, unrecognized, badEntry, notFound
        case ioError, unreachable, proxyUnreachable, userAgentUnconfirmed, notifyFailed, `internal`
        case configLocked, plaintextUnconfirmed
        case other(String)

        static let wire: [String: Code] = [
            "bad_request": .badRequest, "unknown_op": .unknownOp, "locked": .locked,
            "wrong_passphrase": .wrongPassphrase, "stale_key": .staleKey,
            "encryption_unavailable": .encryptionUnavailable,
            "no_config": .noConfig, "config_error": .configError, "history_busy": .historyBusy,
            "busy": .busy, "ambiguous": .ambiguous, "unrecognized": .unrecognized,
            "bad_entry": .badEntry, "not_found": .notFound, "io_error": .ioError,
            "unreachable": .unreachable,
            "proxy_unreachable": .proxyUnreachable, "user_agent_unconfirmed": .userAgentUnconfirmed,
            "notify_failed": .notifyFailed, "internal": .internal,
            "config_locked": .configLocked, "plaintext_unconfirmed": .plaintextUnconfirmed,
        ]

        public init(wire: String) {
            self = Code.wire[wire] ?? .other(wire)
        }

        public var wire: String {
            if case .other(let raw) = self { return raw }
            return Code.wire.first { $0.value == self }!.key
        }
    }

    public var code: Code
    public var message: String
    public var choices: [String]?

    public init(code: Code, message: String, choices: [String]? = nil) {
        self.code = code
        self.message = message
        self.choices = choices
    }

    enum CodingKeys: String, CodingKey { case code, message, choices }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        code = Code(wire: try container.decode(String.self, forKey: .code))
        message = try container.decode(String.self, forKey: .message)
        choices = try container.decodeIfPresent([String].self, forKey: .choices)
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(code.wire, forKey: .code)
        try container.encode(message, forKey: .message)
        try container.encodeIfPresent(choices, forKey: .choices)
    }

    public var errorDescription: String? { message }
}
