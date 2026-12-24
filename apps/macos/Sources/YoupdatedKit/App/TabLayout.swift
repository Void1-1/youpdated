import Foundation

/// Which configs' tabs are in which window
public struct TabLayout: Equatable, Sendable {
    public typealias Tab = AppModel.ID

    public struct Window: Identifiable, Equatable, Sendable {
        public let id: UUID
        public fileprivate(set) var tabs: Set<Tab>
        public fileprivate(set) var selected: Tab
        /// Shows every config at once instead of a tab
        public fileprivate(set) var combined = false
    }

    public private(set) var windows: [Window] = []
    private var frontID: Window.ID?

    public init() {}

    public var front: Window? { windows.first { $0.id == frontID } ?? windows.last }

    public func window(_ id: Window.ID?) -> Window? { windows.first { $0.id == id } }

    public func window(of tab: Tab) -> Window? { windows.first { $0.tabs.contains(tab) } }

    public mutating func bringToFront(_ id: Window.ID) { frontID = id }

    public mutating func place(_ tabs: [Tab]) {
        let missing = tabs.filter { window(of: $0) == nil }
        guard let first = missing.first else { return }
        if let front, let index = windows.firstIndex(where: { $0.id == front.id }) {
            windows[index].tabs.formUnion(missing)
        } else {
            add(Window(id: UUID(), tabs: Set(missing), selected: first))
        }
    }

    public mutating func select(_ tab: Tab) {
        place([tab])
        guard let index = windows.firstIndex(where: { $0.tabs.contains(tab) }) else { return }
        windows[index].selected = tab
        windows[index].combined = false
        frontID = windows[index].id
    }

    public mutating func setCombined(_ on: Bool, in id: Window.ID) {
        guard let index = windows.firstIndex(where: { $0.id == id }) else { return }
        windows[index].combined = on
    }

    public mutating func close(_ tab: Tab, order: [Tab]) {
        guard let index = windows.firstIndex(where: { $0.tabs.contains(tab) }) else { return }
        let shown = order.filter { windows[index].tabs.contains($0) }
        windows[index].tabs.remove(tab)
        guard !windows[index].tabs.isEmpty else {
            windows.remove(at: index)
            return
        }
        guard windows[index].selected == tab, let position = shown.firstIndex(of: tab) else { return }
        let left = shown.filter { $0 != tab }
        windows[index].selected = left[min(position, left.count - 1)]
    }

    public mutating func closeWindow(_ id: Window.ID) {
        windows.removeAll { $0.id == id }
    }

    /// Moves it to a window of its own
    public mutating func separate(_ tab: Tab, order: [Tab]) -> Window.ID? {
        guard let window = window(of: tab), window.tabs.count > 1 else { return nil }
        close(tab, order: order)
        let new = Window(id: UUID(), tabs: [tab], selected: tab)
        add(new)
        return new.id
    }

    /// The tab `steps` after a window's selected one, around the ends
    public func neighbor(in id: Window.ID, steps: Int, order: [Tab]) -> Tab? {
        guard let window = window(id) else { return nil }
        let shown = order.filter { window.tabs.contains($0) }
        if window.combined { return steps > 0 ? shown.first : shown.last }
        guard shown.count > 1, let position = shown.firstIndex(of: window.selected) else { return nil }
        return shown[((position + steps) % shown.count + shown.count) % shown.count]
    }

    private mutating func add(_ window: Window) {
        windows.append(window)
        frontID = window.id
    }
}
