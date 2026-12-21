import Foundation

@MainActor
public protocol AppPlatform: AnyObject {
    func post(_ notifications: [NotificationContent])
    func schedule(_ notifications: [NotificationContent], at date: Date)
    /// Withdraws delivered notifications for these items
    func withdraw(itemIds: [String])
    /// The key stored by "Remember on this computer"
    func storedKey() -> String?
    /// Stores it, or deletes it for nil
    func storeKey(_ key: String?)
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

    public init(_ defaults: UserDefaults = .standard) {
        self.defaults = defaults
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
        get { defaults.object(forKey: "lastDigest") as? Date }
        set { defaults.set(newValue, forKey: "lastDigest") }
    }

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
