import Foundation

@MainActor
public protocol AppPlatform: AnyObject {
    func post(_ notifications: [NotificationContent])
    func schedule(_ notifications: [NotificationContent], at date: Date)
    /// Withdraws a config's delivered notifications for these items
    func withdraw(itemIds: [String], config: ConfigName)
    /// The key stored by "Remember on this computer"
    func storedKey(for config: ConfigName) -> String?
    /// Stores it, or deletes it for nil
    func storeKey(_ key: String?, for config: ConfigName)
    /// Asks whoever is at the Mac to prove they're its user
    func authenticate(reason: String) async -> Bool
    /// Seconds since the last keyboard, mouse, or trackpad input to the Mac
    func idleTime() -> TimeInterval
    func open(_ url: URL)
    /// Where `snapshot.write` should put the widget's snapshot; nil without an app group
    var snapshotURL: URL? { get }
    /// After a new snapshot, so the widget reloads
    func snapshotWritten()
}

/// State that lives with the app rather than the engine
@MainActor
public final class AppDefaults {
    private let defaults: UserDefaults
    public var config = ConfigName.default

    public init(_ defaults: UserDefaults = .standard) {
        self.defaults = defaults
    }

    /// The same defaults, for another config's model
    public func copy() -> AppDefaults {
        AppDefaults(defaults)
    }

    public var pause: Pause {
        get {
            defaults.data(forKey: "pause").flatMap { try? JSONDecoder().decode(Pause.self, from: $0) } ?? .none
        }
        set {
            defaults.set(try? JSONEncoder().encode(newValue), forKey: "pause")
        }
    }

    public var lastDigest: Date? {
        get { defaults.object(forKey: Self.lastDigestKey(config)) as? Date }
        set { defaults.set(newValue, forKey: Self.lastDigestKey(config)) }
    }

    private static func lastDigestKey(_ config: ConfigName) -> String {
        config == .default ? "lastDigest" : key("lastDigest", config)
    }

    private static func key(_ setting: String, _ config: ConfigName) -> String {
        "config.\(config.value).\(setting)"
    }

    /// Settings → Advanced
    public var usesMultipleConfigs: Bool {
        get { defaults.bool(forKey: "usesMultipleConfigs") }
        set { defaults.set(newValue, forKey: "usesMultipleConfigs") }
    }

    /// The order of the configs' tabs and shortcuts
    public var configOrder: [String] {
        get { defaults.stringArray(forKey: "configOrder") ?? [] }
        set { defaults.set(newValue, forKey: "configOrder") }
    }

    /// Settings → View, while multiple configs are on
    public var tabDetail: TabDetail {
        get { defaults.string(forKey: "tabDetail").flatMap(TabDetail.init(rawValue:)) ?? .updates }
        set { defaults.set(newValue.rawValue, forKey: "tabDetail") }
    }

    /// Settings → View, while multiple configs are on
    public var showsCombined: Bool {
        get { defaults.object(forKey: "showsCombined") as? Bool ?? true }
        set { defaults.set(newValue, forKey: "showsCombined") }
    }

    public var groupsCombinedByConfig: Bool {
        get { defaults.bool(forKey: "groupsCombinedByConfig") }
        set { defaults.set(newValue, forKey: "groupsCombinedByConfig") }
    }

    /// Settings → Configs
    public func opensAtLaunch(_ config: ConfigName) -> Bool? {
        defaults.object(forKey: Self.key("opensAtLaunch", config)) as? Bool
    }

    public func setOpensAtLaunch(_ on: Bool, for config: ConfigName) {
        defaults.set(on, forKey: Self.key("opensAtLaunch", config))
    }

    public func checksWhenClosed(_ config: ConfigName) -> Bool? {
        defaults.object(forKey: Self.key("checksWhenClosed", config)) as? Bool
    }

    public func setChecksWhenClosed(_ on: Bool, for config: ConfigName) {
        defaults.set(on, forKey: Self.key("checksWhenClosed", config))
    }

    public func move(from old: ConfigName, to new: ConfigName) {
        for setting in Self.perConfig {
            defaults.set(defaults.object(forKey: Self.key(setting, old)), forKey: Self.key(setting, new))
        }
        forget(old)
    }

    public func forget(_ config: ConfigName) {
        for setting in Self.perConfig {
            defaults.removeObject(forKey: Self.key(setting, config))
        }
    }

    private static let perConfig = ["lastDigest", "opensAtLaunch", "checksWhenClosed"]

    /// If the first launch's choices (Start at login) have been made
    public var launchedBefore: Bool {
        get { defaults.bool(forKey: "launchedBefore") }
        set { defaults.set(newValue, forKey: "launchedBefore") }
    }

    /// The version that ran last, for What's New
    public var lastVersion: String? {
        get { defaults.string(forKey: "lastVersion") }
        set { defaults.set(newValue, forKey: "lastVersion") }
    }

    public var pendingUpdate: String? {
        get { defaults.string(forKey: "pendingUpdate") }
        set { defaults.set(newValue, forKey: "pendingUpdate") }
    }

    public var downloadedInstaller: String? {
        get { defaults.string(forKey: "downloadedInstaller") }
        set { defaults.set(newValue, forKey: "downloadedInstaller") }
    }

    /// Settings → Advanced
    public var hidesSelfWatchSuggestions: Bool {
        get { defaults.bool(forKey: "hidesSelfWatchSuggestions") }
        set { defaults.set(newValue, forKey: "hidesSelfWatchSuggestions") }
    }

    /// Settings → General: the menu bar, the Dock, or both
    public var presence: AppPresence {
        get { defaults.string(forKey: "presence").flatMap(AppPresence.init(rawValue:)) ?? .menuBar }
        set { defaults.set(newValue.rawValue, forKey: "presence") }
    }

    /// Settings → View → App Icons
    public var appIcon: AppIconOptions {
        get {
            defaults.data(forKey: "appIcon").flatMap { try? JSONDecoder().decode(AppIconOptions.self, from: $0) } ?? .standard
        }
        set {
            defaults.set(try? JSONEncoder().encode(newValue), forKey: "appIcon")
        }
    }

    /// Settings → Privacy
    public var autoLock: AutoLock {
        get {
            defaults.data(forKey: "autoLock").flatMap { try? JSONDecoder().decode(AutoLock.self, from: $0) } ?? .standard
        }
        set {
            defaults.set(try? JSONEncoder().encode(newValue), forKey: "autoLock")
        }
    }

    /// Settings → View
    public var viewOptions: ViewOptions {
        get {
            defaults.data(forKey: "viewOptions").flatMap { try? JSONDecoder().decode(ViewOptions.self, from: $0) } ?? .standard
        }
        set {
            defaults.set(try? JSONEncoder().encode(newValue), forKey: "viewOptions")
        }
    }
}
