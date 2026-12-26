import Foundation
import Observation

/// What a config's tab shows beside its name
public enum TabDetail: String, CaseIterable, Sendable {
    case updates, count, shortcut, none

    public var title: String {
        switch self {
        case .updates: String(localized: "New Updates")
        case .count: String(localized: "New Updates (Number Only)")
        case .shortcut: String(localized: "Keyboard Shortcut")
        case .none: String(localized: "Nothing")
        }
    }
}

/// Settings for the app, which all open config's `AppModel` shares. Kept in UserDefaults
@MainActor
@Observable
public final class AppPreferences {
    @ObservationIgnored private let defaults: AppDefaults
    @ObservationIgnored private var autoLockChanged: [() -> Bool] = []

    /// Settings → View
    public var viewOptions: ViewOptions {
        didSet { defaults.viewOptions = viewOptions }
    }
    public var tabDetail: TabDetail {
        didSet { defaults.tabDetail = tabDetail }
    }
    public var showsCombined: Bool {
        didSet { defaults.showsCombined = showsCombined }
    }
    public var groupsCombinedByConfig: Bool {
        didSet { defaults.groupsCombinedByConfig = groupsCombinedByConfig }
    }
    public var hidesSelfWatchSuggestions: Bool {
        didSet { defaults.hidesSelfWatchSuggestions = hidesSelfWatchSuggestions }
    }
    /// Settings → General
    public var presence: AppPresence {
        didSet { defaults.presence = presence }
    }
    /// Settings → View → App Icons
    public var appIcon: AppIconOptions {
        didSet { defaults.appIcon = appIcon }
    }
    /// Settings → Privacy
    public var autoLock: AutoLock {
        didSet {
            defaults.autoLock = autoLock
            autoLockChanged.removeAll { !$0() }
        }
    }

    public init(_ defaults: AppDefaults) {
        self.defaults = defaults
        viewOptions = defaults.viewOptions
        tabDetail = defaults.tabDetail
        showsCombined = defaults.showsCombined
        groupsCombinedByConfig = defaults.groupsCombinedByConfig
        hidesSelfWatchSuggestions = defaults.hidesSelfWatchSuggestions
        presence = defaults.presence
        appIcon = defaults.appIcon
        autoLock = defaults.autoLock
    }

    func onAutoLockChange(_ changed: @escaping () -> Bool) {
        autoLockChanged.append(changed)
    }
}
