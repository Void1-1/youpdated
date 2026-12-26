import AppKit
import SwiftUI
import YoupdatedKit

/// Which tabs each window has, each config's window state, and what a view can do with them
@MainActor
@Observable
public final class ConfigWindows {
    @ObservationIgnored private var states: [AppModel.ID: WindowState] = [:]
    @ObservationIgnored private var combinedStates: [TabLayout.Window.ID: [AppModel.ID: WindowState]] = [:]
    public var layout = TabLayout() {
        didSet {
            guard layout != oldValue else { return }
            combinedStates = combinedStates.filter { layout.window($0.key) != nil }
            layoutChanged()
        }
    }
    @ObservationIgnored public var layoutChanged: () -> Void = {}
    /// The window whose list of configs is open
    var listShown: TabLayout.Window.ID?
    /// The Settings window's pane and config
    @ObservationIgnored weak var settings: SettingsNavigation?
    @ObservationIgnored public var open: (AppModel) -> Void = { _ in }
    @ObservationIgnored public var openBehind: (AppModel) -> Void = { _ in }
    @ObservationIgnored public var showFront: () -> Void = {}
    @ObservationIgnored public var combine: (TabLayout.Window.ID?) -> Void = { _ in }
    @ObservationIgnored public var close: (AppModel) -> Void = { _ in }
    @ObservationIgnored public var closeOthers: (AppModel) -> Void = { _ in }
    @ObservationIgnored public var separate: (AppModel) -> Void = { _ in }
    @ObservationIgnored public var closeFront: () -> Void = {}
    @ObservationIgnored public var step: (Int) -> Void = { _ in }
    /// The New Config sheet, on the tab used last
    @ObservationIgnored public var newConfig: () -> Void = {}

    public init() {}

    public func state(_ model: AppModel) -> WindowState {
        if let state = states[model.id] { return state }
        let state = WindowState()
        states[model.id] = state
        return state
    }

    /// `window`: the combined window it's shown in, if it isn't in its own tab
    public func state(_ model: AppModel, in window: TabLayout.Window.ID?) -> WindowState {
        guard let window else { return state(model) }
        if let state = combinedStates[window]?[model.id] { return state }
        let state = WindowState()
        state.mode = combinedStates[window]?.values.first?.mode ?? .updates
        combinedStates[window, default: [:]][model.id] = state
        return state
    }

    /// The state of what the front window shows
    public func frontState(_ configs: ConfigsModel) -> WindowState {
        guard let front = layout.front, let model = shown(front, configs) else { return state(configs.active) }
        return state(model, in: front.combined && configs.canCombine ? front.id : nil)
    }

    /// Stay on Following or Updates when going from the combined view to a config's tab
    public func keepPage(for model: AppModel, _ configs: ConfigsModel) {
        guard let front = layout.front, front.combined, configs.canCombine else { return }
        state(model).mode = frontState(configs).mode
    }

    /// The model whose toolbar and state a window uses
    public func shown(_ window: TabLayout.Window, _ configs: ConfigsModel) -> AppModel? {
        let selected = configs.model(window.selected)
        guard window.combined && configs.canCombine else { return selected }
        let combined = configs.addable
        return combined.first { $0 === selected } ?? combined.first ?? selected
    }

    /// Control-1 to 9
    func choose(_ model: AppModel) {
        if let settings, settings.isPerConfig, NSApp.keyWindow?.identifier?.rawValue.contains("Settings") == true {
            settings.config = model.id
        } else {
            open(model)
        }
    }

    /// Settings → View → Show Combined
    func showCombined(_ on: Bool, _ preferences: AppPreferences) {
        preferences.showsCombined = on
        guard !on else { return }
        for window in layout.windows where window.combined { layout.setCombined(false, in: window.id) }
    }

    public func forget(_ model: AppModel) {
        states[model.id] = nil
        for window in combinedStates.keys { combinedStates[window]?[model.id] = nil }
    }
}

/// A config's initial on a color from its name. `default` has a symbol instead
public struct ConfigBadge: View {
    let name: ConfigName
    let size: CGFloat

    public init(_ name: ConfigName, size: CGFloat = 28) {
        self.name = name
        self.size = size
    }

    private static func monogram(_ name: ConfigName) -> Monogram {
        Monogram(source: "config", key: name.value, display: name.display)
    }

    static func color(_ name: ConfigName) -> Color {
        name == .default ? .accentColor : Color(rgb: monogram(name).color.rgb)
    }

    public var body: some View {
        let monogram = Self.monogram(name), color = Self.color(name)
        ZStack {
            LinearGradient(colors: [color.mix(with: .white, by: 0.12), color], startPoint: .top, endPoint: .bottom)
            Group {
                if name == .default {
                    Image(systemName: "person.fill")
                } else {
                    Text(monogram.initials).fontDesign(.rounded)
                }
            }
            .font(.system(size: size * 0.5, weight: .semibold))
            .foregroundStyle(.white)
        }
        .frame(width: size, height: size)
        .clipShape(RoundedRectangle(cornerRadius: size * 0.24, style: .continuous))
        .accessibilityHidden(true)
    }
}

/// Which config something is from, in the combined view
struct CombinedBadge: View {
    @Environment(AppModel.self) private var model
    @Environment(\.combined) private var combined

    var body: some View {
        if combined != nil { ConfigBadgeButton(size: 14) }
    }
}

/// Opens the config's tab from the combined view, on the same page
struct ConfigBadgeButton: View {
    let size: CGFloat
    var titled = false
    @Environment(AppModel.self) private var model
    @Environment(ConfigWindows.self) private var windows: ConfigWindows?
    @State private var hovering = false

    var body: some View {
        let name = model.configName.display
        Button { windows?.open(model) } label: {
            HStack(spacing: 6) {
                ConfigBadge(model.configName, size: size)
                    .overlay {
                        RoundedRectangle(cornerRadius: size * 0.24, style: .continuous).fill(.white.opacity(hovering ? 0.25 : 0))
                    }
                if titled { Text(name).font(.headline) }
            }
            .padding(titled ? 0 : 4)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .padding(titled ? 0 : -4)
        .onHover { hovering = $0 }
        .help(String(localized: "Open \(name)"))
        .accessibilityLabel(String(localized: "Open \(name)"))
    }
}
