import Foundation

/// Updates from one config, or from several as one feed
@MainActor
public struct CombinedFeed {
    public struct Entry: Identifiable {
        public let model: AppModel
        public let card: FeedCard
        public var id: String { "\(model.id)|\(card.id)" }
    }

    @MainActor
    public struct Section: @MainActor Identifiable {
        public let kind: FeedSectionKind
        public var config: AppModel?
        public let entries: [Entry]
        public var id: String { config.map { "config-\($0.id)" } ?? kind.id }
        public var title: String { config?.configName.display ?? kind.title }
    }

    public struct Upcoming: Identifiable {
        public let model: AppModel
        public let item: UpcomingItem
        public var id: String { "\(model.id)|\(item.id)" }
    }

    public let heading: FeedHeading
    public let update: AppUpdate?
    public let updateModel: AppModel?
    public let upcoming: [Upcoming]
    public let sections: [Section]
    public let filtered: AppModel?

    public var entries: [Entry] { sections.flatMap(\.entries) }
    public var isEmpty: Bool { sections.isEmpty && update == nil && upcoming.isEmpty }

    public init(_ models: [AppModel], byConfig: Bool = false) {
        filtered = models.first { $0.feed.targetFilter != nil }
        let shown = filtered.map { [$0] } ?? models
        let layouts = shown.map { (model: $0, layout: byConfig ? $0.feed.layout(grouping: ViewOptions.Grouping.none) : $0.feed.layout) }
        let withUpdate = layouts.first { $0.layout.update != nil }
        update = withUpdate?.layout.update
        updateModel = withUpdate?.model
        guard layouts.count != 1 || byConfig else {
            let (model, layout) = layouts[0]
            heading = layout.heading
            upcoming = layout.upcoming.map { Upcoming(model: model, item: $0) }
            sections = layout.sections.map { section in
                Section(kind: section.kind, entries: section.cards.map { Entry(model: model, card: $0) })
            }
            return
        }
        let first = models.first
        heading = Feed.heading(
            unread: layouts.flatMap(\.layout.unread), status: FeedStatus(combining: shown.map(\.feed.status)),
            now: first?.currentDate ?? Date(), calendar: first?.calendar ?? .current)
        upcoming = layouts
            .flatMap { model, layout in layout.upcoming.map { Upcoming(model: model, item: $0) } }
            .sorted { ($0.item.due ?? .distantFuture) < ($1.item.due ?? .distantFuture) }
        var cards: [FeedSectionKind: [Entry]] = [:]
        for (model, layout) in layouts {
            for section in layout.sections {
                cards[section.kind, default: []] += section.cards.map { Entry(model: model, card: $0) }
            }
        }
        let own: [Section] = !byConfig ? [] : shown.compactMap { model in
            let entries = cards[.all, default: []].filter { $0.model === model }
            return entries.isEmpty ? nil : Section(kind: .all, config: model, entries: entries)
        }
        if byConfig { cards[.all] = nil }
        sections = own + Feed.order(Array(cards.keys)).map { kind in
            Section(kind: kind, entries: cards[kind, default: []].sorted { a, b in
                if a.card.isHistory != b.card.isHistory { return !a.card.isHistory }
                if a.card.date != b.card.date { return a.card.date > b.card.date }
                return a.id < b.id
            })
        }
    }

    public var selected: Entry? {
        entries.first { $0.model.feed.selectedID == $0.card.id }
    }

    @discardableResult
    public func move(by offset: Int) -> Entry? {
        let entries = entries
        guard !entries.isEmpty else { return nil }
        let index = selected.flatMap { current in entries.firstIndex { $0.id == current.id } }
        let next = entries[index.map { min(max($0 + offset, 0), entries.count - 1) } ?? (offset > 0 ? 0 : entries.count - 1)]
        for model in Set(entries.map(\.model.id)) where model != next.model.id {
            entries.first { $0.model.id == model }?.model.feed.deselect()
        }
        next.model.feed.selectedID = next.card.id
        next.model.feed.showsSelection = true
        return next
    }
}

extension FeedStatus {
    init(combining all: [FeedStatus]) {
        let checking = all.filter(\.checking)
        let progress = checking.compactMap(\.progress)
        self.init(
            lastCheck: all.compactMap(\.lastCheck).min(), checking: !checking.isEmpty,
            progress: progress.isEmpty ? nil : ProgressEvent(
                done: progress.reduce(0) { $0 + $1.done }, of: progress.reduce(0) { $0 + $1.of }),
            pause: all.first?.pause ?? .none,
            connection: all.contains { $0.connection == .online } ? .online : all.first?.connection ?? .online,
            pending: all.reduce(0) { $0 + $1.pending })
    }
}

@MainActor
public struct CombinedFollowing {
    public struct RowID: Hashable, Sendable {
        public let config: AppModel.ID
        public let key: TargetKey

        public init(config: AppModel.ID, key: TargetKey) {
            self.config = config
            self.key = key
        }
    }

    public struct Entry: Identifiable {
        public let model: AppModel
        public let row: FollowingRow
        public var id: RowID { RowID(config: model.id, key: row.id) }
    }

    public struct Group: Identifiable {
        public let title: String
        public let entries: [Entry]
        public var id: String { title }
    }

    /// Youpdated's own entries
    public let own: [Entry]
    public let groups: [Group]

    public var entries: [Entry] { own + groups.flatMap(\.entries) }

    public init(_ models: [AppModel]) {
        var own: [Entry] = []
        var rows: [String: [Entry]] = [:]
        for model in models {
            let layout = Following.build(
                targets: model.sources.targets, items: model.inbox.items, filter: model.feed.filter,
                now: model.currentDate, calendar: model.calendar)
            if let row = layout.own { own.append(Entry(model: model, row: row)) }
            for group in layout.groups {
                rows[group.title, default: []] += group.rows.map { Entry(model: model, row: $0) }
            }
        }
        self.own = own
        groups = rows.keys.sorted { $0.localizedStandardCompare($1) == .orderedAscending }.map { title in
            Group(title: title, entries: rows[title, default: []].enumerated().sorted { a, b in
                let order = a.element.row.target.display.localizedStandardCompare(b.element.row.target.display)
                return order == .orderedSame ? a.offset < b.offset : order == .orderedAscending
            }.map(\.element))
        }
    }
}
