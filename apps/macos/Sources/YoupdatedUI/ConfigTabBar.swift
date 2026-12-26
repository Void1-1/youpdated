import SwiftUI
import YoupdatedKit

/// The tabs of a window while multiple configs are on
public struct ConfigTabBar: View {
    let window: TabLayout.Window
    @Environment(ConfigsModel.self) private var configs
    @Environment(ConfigWindows.self) private var windows

    static let height: CGFloat = 36
    private static let tabWidth: CGFloat = 112
    private static let spacing: CGFloat = 4

    public init(window: TabLayout.Window) {
        self.window = window
    }

    private var tabs: [AppModel] { configs.models.filter { window.tabs.contains($0.id) } }
    private var combined: Bool { window.combined && configs.canCombine }

    public var body: some View {
        HStack(spacing: 6) {
            if configs.canCombine {
                CombinedTab(selected: combined) { windows.combine(window.id) }
                Divider().frame(height: 18)
            }
            GeometryReader { geometry in
                let count = CGFloat(max(tabs.count, 1))
                let width = max(Self.tabWidth, (geometry.size.width - Self.spacing * (count - 1)) / count)
                ScrollViewReader { scroll in
                    ScrollView(.horizontal) {
                        HStack(spacing: Self.spacing) {
                            ForEach(Array(tabs.enumerated()), id: \.element.id) { index, model in
                                ConfigTab(model: model, selected: model.id == window.selected && !combined, alone: tabs.count == 1)
                                    .frame(width: width)
                                    .reorders(index, of: tabs.count, step: width + Self.spacing, axis: .horizontal) {
                                        configs.move(model, toPlaceOf: tabs[$0])
                                    }
                                    .id(model.id)
                            }
                        }
                        .frame(height: Self.height)
                    }
                    .scrollIndicators(.never)
                    .onChange(of: window.selected, initial: true) { _, tab in scroll.scrollTo(tab) }
                    .onChange(of: tabs.count) { scroll.scrollTo(window.selected) }
                }
            }
            HStack(spacing: 2) {
                BarButton(symbol: "chevron.down", title: String(localized: "All Configs")) {
                    windows.listShown = windows.listShown == window.id ? nil : window.id
                }
                .popover(isPresented: Binding(
                    get: { windows.listShown == window.id }, set: { if !$0 { windows.listShown = nil } }
                ), arrowEdge: .bottom) {
                    ConfigList(window: window, combined: combined)
                }
                BarButton(symbol: "plus", title: String(localized: "New Config")) { windows.newConfig() }
            }
        }
        .padding(.horizontal, 8)
        .frame(height: Self.height)
        .background(.bar)
        .overlay(alignment: .bottom) { Divider() }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(String(localized: "Configs"))
    }
}

private struct BarButton: View {
    let symbol: String
    let title: String
    let action: () -> Void
    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            Image(systemName: symbol)
                .fontWeight(.medium)
                .foregroundStyle(.primary)
                .frame(width: 24, height: 24)
                .background(.primary.opacity(hovering ? 0.1 : 0), in: RoundedRectangle(cornerRadius: 6, style: .continuous))
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .onHover { hovering = $0 }
        .help(title)
        .accessibilityLabel(title)
    }
}

private struct CloseTabButton: View {
    let name: String
    let action: () -> Void
    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            Image(systemName: "xmark")
                .font(.system(size: 9, weight: .bold))
                .foregroundStyle(hovering ? .primary : .secondary)
                .frame(width: 18, height: 18)
                .background(.primary.opacity(hovering ? 0.2 : 0), in: RoundedRectangle(cornerRadius: 5, style: .continuous))
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .onHover { hovering = $0 }
        .help(String(localized: "Close \(name)"))
        .accessibilityLabel(String(localized: "Close \(name)"))
    }
}

/// The highlight of a tab, and of a row in the list
private struct TabBackground: View {
    let selected: Bool
    let hovering: Bool
    var resting = 0.04
    @Environment(\.appearsActive) private var active

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: 7, style: .continuous)
        if selected {
            let color = active ? Color.accentColor : Color.secondary
            shape.fill(color.opacity(0.28)).overlay { shape.strokeBorder(color.opacity(0.7)) }
        } else {
            shape.fill(Color.primary.opacity(hovering ? 0.1 : resting))
        }
    }
}

/// Pinned before the tabs
private struct CombinedTab: View {
    let selected: Bool
    let action: () -> Void
    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            HStack(spacing: 5) {
                Image(systemName: "square.stack").font(.system(size: 12))
                Text(String(localized: "Combined")).fontWeight(selected ? .semibold : .regular)
            }
            .foregroundStyle(selected ? .primary : .secondary)
            .fixedSize()
            .padding(.horizontal, 8)
            .frame(height: 26)
            .background { TabBackground(selected: selected, hovering: hovering) }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .onHover { hovering = $0 }
        .help(String(localized: "Updates and Following from all your unlocked configs"))
        .accessibilityAddTraits(selected ? .isSelected : [])
    }
}

private struct ConfigTab: View {
    let model: AppModel
    let selected: Bool
    let alone: Bool
    @Environment(ConfigsModel.self) private var configs
    @Environment(ConfigWindows.self) private var windows
    @State private var hovering = false

    private var name: String { model.configName.display }
    private var locked: Bool { configs.isLocked(model) }

    var body: some View {
        Button { windows.open(model) } label: {
            ViewThatFits(in: .horizontal) {
                if model.preferences.tabDetail == .updates && model.unread > 0 && !locked {
                    label(String(localized: "\(model.unread) new"))
                }
                label(detail)
            }
            .padding(.horizontal, 8)
            .frame(maxWidth: .infinity)
            .frame(height: 26)
            .background { TabBackground(selected: selected, hovering: hovering) }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .overlay(alignment: .trailing) {
            if hovering {
                CloseTabButton(name: name) { windows.close(model) }.padding(.trailing, 4)
            }
        }
        .onHover { hovering = $0 }
        .help(name)
        .accessibilityLabel(locked ? String(localized: "\(name), locked") : name)
        .accessibilityAddTraits(selected ? .isSelected : [])
        .accessibilityAction(named: String(localized: "Close Tab")) { windows.close(model) }
        .contextMenu {
            if model.offersLock {
                Button(String(localized: "Lock \(name)")) { Task { await model.lock() } }.disabled(!model.canLock)
                Divider()
            }
            Button(String(localized: "Close Tab")) { windows.close(model) }
            Button(String(localized: "Close Other Tabs")) { windows.closeOthers(model) }.disabled(alone)
            Button(String(localized: "Move Tab to New Window")) { windows.separate(model) }.disabled(alone)
        }
    }

    private var detail: String? {
        switch model.preferences.tabDetail {
        case .updates, .count: model.unread > 0 && !locked ? model.unread.formatted() : nil
        case .shortcut: configs.shortcut(model).map { "⌃\($0)" }
        case .none: nil
        }
    }

    private func label(_ detail: String?) -> some View {
        HStack(spacing: 6) {
            ConfigSymbol(model: model, size: 16)
            Text(name)
                .fontWeight(selected ? .semibold : .regular)
                .foregroundStyle(selected ? .primary : .secondary)
                .lineLimit(1)
            Spacer(minLength: 0)
            if let detail {
                Text(detail)
                    .font(.caption.monospacedDigit())
                    .foregroundStyle(.secondary)
                    .fixedSize()
                    .opacity(hovering ? 0 : 1)
            }
        }
    }
}

/// A badge or lock
private struct ConfigSymbol: View {
    let model: AppModel
    let size: CGFloat
    @Environment(ConfigsModel.self) private var configs

    var body: some View {
        if configs.isLocked(model) {
            Image(systemName: "lock.fill")
                .font(.system(size: size * 0.7))
                .foregroundStyle(.secondary)
                .frame(width: size, height: size)
        } else {
            ConfigBadge(model.configName, size: size)
        }
    }
}

/// All configs, which are open, and the order
struct ConfigList: View {
    let window: TabLayout.Window
    let combined: Bool
    @Environment(ConfigsModel.self) private var configs

    private static let row: CGFloat = 32

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ScrollView {
                VStack(spacing: 2) {
                    ForEach(Array(configs.models.enumerated()), id: \.element.id) { index, model in
                        ConfigListItem(model: model, selected: model.id == window.selected && !combined)
                            .frame(height: Self.row)
                            .reorders(index, of: configs.models.count, step: Self.row + 2, axis: .vertical) {
                                configs.move(model, toPlaceOf: configs.models[$0])
                            }
                    }
                }
                .padding(8)
            }
            .scrollBounceBehavior(.basedOnSize)
            .frame(height: min(CGFloat(configs.models.count) * (Self.row + 2) + 14, 354))
            Divider()
            Text(String(localized: "Drag to reorder."))
                .font(.caption)
                .foregroundStyle(.secondary)
                .padding(.horizontal, 16)
                .padding(.vertical, 8)
        }
        .frame(width: 270)
    }
}

private struct ConfigListItem: View {
    let model: AppModel
    let selected: Bool
    @Environment(ConfigsModel.self) private var configs
    @Environment(ConfigWindows.self) private var windows
    @State private var hovering = false

    var body: some View {
        let open = configs.hasTab(model), name = model.configName.display
        Button {
            windows.listShown = nil
            windows.open(model)
        } label: {
            HStack(spacing: 8) {
                Circle()
                    .fill(Color.accentColor)
                    .frame(width: 6, height: 6)
                    .opacity(open ? 1 : 0)
                ConfigSymbol(model: model, size: 18)
                Text(name).fontWeight(selected ? .semibold : .regular).lineLimit(1)
                Spacer(minLength: 4)
                if model.unread > 0 && !configs.isLocked(model) {
                    Text(String(localized: "\(model.unread) new")).font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                }
                if let digit = configs.shortcut(model) {
                    Text(verbatim: "⌃\(digit)").font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                }
                Color.clear.frame(width: 18, height: 18)
            }
            .padding(.horizontal, 8)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .opacity(open ? 1 : 0.7)
            .background { TabBackground(selected: selected, hovering: hovering, resting: 0) }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .overlay(alignment: .trailing) {
            if open {
                CloseTabButton(name: name) { windows.close(model) }.padding(.trailing, 8)
            }
        }
        .onHover { hovering = $0 }
        .accessibilityLabel(configs.isLocked(model) ? String(localized: "\(name), locked") : name)
        .accessibilityValue(open ? String(localized: "Open") : String(localized: "Closed"))
        .accessibilityAddTraits(selected ? .isSelected : [])
        .contextMenu { MoveConfigButtons(model: model) }
        .accessibilityActions { MoveConfigButtons(model: model) }
    }
}

/// Reordering without dragging
struct MoveConfigButtons: View {
    let model: AppModel
    @Environment(ConfigsModel.self) private var configs: ConfigsModel?

    var body: some View {
        if let configs, let index = configs.models.firstIndex(where: { $0 === model }) {
            Button(String(localized: "Move Up")) { configs.move(model, toPlaceOf: configs.models[index - 1]) }
                .disabled(index == 0)
            Button(String(localized: "Move Down")) { configs.move(model, toPlaceOf: configs.models[index + 1]) }
                .disabled(index == configs.models.count - 1)
        }
    }
}

extension View {
    func reorders(_ position: Int, of count: Int, step: CGFloat, axis: Axis, move: @escaping (Int) -> Void) -> some View {
        modifier(Reorders(position: position, count: count, step: step, axis: axis, move: move))
    }
}

private struct Reorders: ViewModifier {
    let position: Int
    let count: Int
    let step: CGFloat
    let axis: Axis
    let move: (Int) -> Void
    @State private var start: Int?
    @State private var distance: CGFloat = 0
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    func body(content: Content) -> some View {
        let offset = start.map { distance - CGFloat(position - $0) * step } ?? 0
        content
            .offset(x: axis == .horizontal ? offset : 0, y: axis == .vertical ? offset : 0)
            .zIndex(start == nil ? 0 : 1)
            .highPriorityGesture(
                DragGesture(minimumDistance: 6, coordinateSpace: .global)
                    .onChanged { drag in
                        let from = start ?? position
                        start = from
                        distance = axis == .horizontal ? drag.translation.width : drag.translation.height
                        let over = min(max(from + Int((distance / step).rounded()), 0), count - 1)
                        if over != position { withAnimation(Motion.expand(reduceMotion)) { move(over) } }
                    }
                    .onEnded { _ in
                        withAnimation(Motion.expand(reduceMotion)) {
                            start = nil
                            distance = 0
                        }
                    }
            )
    }
}
