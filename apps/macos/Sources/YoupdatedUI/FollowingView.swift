import SwiftUI
import YoupdatedKit

/// Watched targets, by source. From every unlocked config in the combined view
struct FollowingView: View {
    @Environment(AppModel.self) private var model
    @Environment(WindowState.self) private var window
    @Environment(ConfigWindows.self) private var windows: ConfigWindows?
    @Environment(\.combined) private var combined
    @Environment(\.combinedWindow) private var combinedWindow
    @State private var selection: CombinedFollowing.RowID?
    @FocusState private var listFocused: Bool

    private var models: [AppModel] { combined ?? [model] }

    private func state(_ config: AppModel) -> WindowState {
        config === model ? window : windows?.state(config, in: combinedWindow) ?? window
    }

    private var unwatched: AppModel? {
        models.first { $0.isDefault && $0.watchesSelf == false && !$0.hidesSelfWatchSuggestions }
    }

    var body: some View {
        let layout = CombinedFollowing(models)
        let filter = model.feed.filter
        ScrollViewReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: 2) {
                    ForEach(models) { model in
                        if !model.sources.pending.isEmpty && filter.isEmpty {
                            PendingSection().environment(model)
                        }
                    }
                    ForEach(layout.own) { row($0) }
                    if filter.isEmpty, let unwatched {
                        WatchYoupdatedRow().environment(unwatched)
                    }
                    ForEach(layout.groups) { group in
                        SectionTitle(text: group.title)
                        ForEach(group.entries) { row($0) }
                    }
                    if layout.entries.isEmpty && !filter.isEmpty {
                        ContentUnavailableView.search(text: filter)
                    }
                }
                .padding(.horizontal, 20)
                .padding(.vertical, 16)
                .frame(maxWidth: 640, alignment: .leading)
                .frame(maxWidth: .infinity)
            }
            .focusable()
            .focusEffectDisabled()
            .focused($listFocused)
            .onAppear { listFocused = true }
            .onKeyPress(.upArrow) { move(-1, layout, proxy) }
            .onKeyPress(.downArrow) { move(1, layout, proxy) }
            .onKeyPress(.return) { showUpdates(selection) }
            .onDeleteCommand { remove(selection) }
            .onChange(of: highlighted, initial: true) { _, row in
                guard let row else { return }
                selection = row
                withAnimation(.easeOut(duration: 0.12)) { proxy.scrollTo(row, anchor: .center) }
                for model in models { state(model).highlighted = nil }
            }
        }
    }

    private var highlighted: CombinedFollowing.RowID? {
        for model in models {
            if let key = state(model).highlighted { return .init(config: model.id, key: key) }
        }
        return nil
    }

    private func row(_ entry: CombinedFollowing.Entry) -> some View {
        let model = entry.model, row = entry.row, window = state(entry.model)
        return FollowingRowView(row: row, selected: selection == entry.id)
            .id(entry.id)
            .contentShape(Rectangle())
            .onTapGesture { open(entry.id) }
            .accessibilityAction { open(entry.id) }
            .contextMenu {
                Button(String(localized: "Show Updates")) { _ = showUpdates(entry.id) }
                Menu(String(localized: "Priority")) {
                    PriorityChoices(selection: row.target.priority) { new in
                        Task { await model.inbox.setPriority(new, for: row.id) }
                    }
                }
                // Videos and news posts get only their source's skip tags
                if model.sources.canFilter {
                    Button(String(localized: "Filters…")) { window.filtering = row.target }
                }
                if model.sources.canSetInstalled && Following.takesInstalled(row.target) {
                    Button(String(localized: "Installed Version…")) { window.settingInstalled = row.target }
                }
                Divider()
                Button(String(localized: "Stop Following…"), role: .destructive) { window.removing = row.target }
            }
            .environment(model)
            .environment(window)
    }

    private func move(_ offset: Int, _ layout: CombinedFollowing, _ proxy: ScrollViewProxy) -> KeyPress.Result {
        let keys = layout.entries.map(\.id)
        guard !keys.isEmpty else { return .ignored }
        let index = keys.firstIndex { $0 == selection }
        let next = index.map { min(max($0 + offset, 0), keys.count - 1) } ?? 0
        selection = keys[next]
        proxy.scrollTo(keys[next], anchor: .center)
        return .handled
    }

    private func open(_ id: CombinedFollowing.RowID) {
        selection = id
        _ = showUpdates(id)
    }

    private func find(_ id: CombinedFollowing.RowID?) -> (model: AppModel, target: Target)? {
        guard let id, let model = models.first(where: { $0.id == id.config }),
              let target = model.sources.targets.first(where: { $0.id == id.key })
        else { return nil }
        return (model, target)
    }

    /// Selecting a row filters Updates to that target
    private func showUpdates(_ id: CombinedFollowing.RowID?) -> KeyPress.Result {
        guard let (model, target) = find(id) else { return .ignored }
        for other in models where other !== model { other.feed.showOnly(nil) }
        model.feed.showOnly(target.ref)
        window.mode = .updates
        return .handled
    }

    private func remove(_ id: CombinedFollowing.RowID?) {
        guard let (model, target) = find(id) else { return }
        state(model).removing = target
    }
}

struct FollowingRowView: View {
    let row: FollowingRow
    let selected: Bool
    @Environment(AppModel.self) private var model
    @State private var hovering = false

    var body: some View {
        HStack(spacing: 10) {
            IconView(source: row.target.source, key: row.target.key, name: row.target.display,
                        size: 28, starred: row.target.starred)
            VStack(alignment: .leading, spacing: 1) {
                Text(row.target.starred ? String(localized: "Youpdated") : row.target.display)
                    .lineLimit(1)
                if let title = row.latestTitle {
                    Text(title)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                        .truncationMode(.tail)
                        .help(title)
                }
            }
            Spacer(minLength: 8)
            CombinedBadge()
            version
                .monospacedDigit()
                .lineLimit(1)
                .frame(minWidth: 60, alignment: .trailing)
                .help(row.target.starred ? "" : row.target.installed.map {
                    String(localized: "You have \(Feed.versionText($0))")
                } ?? "")
            PriorityMenu(priority: row.target.priority, target: row.id)
                .frame(width: 28)
            status
                .frame(width: 18)
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 6)
        .background {
            RoundedRectangle(cornerRadius: 8, style: .continuous)
                .fill(selected ? AnyShapeStyle(Color.accentColor.opacity(0.14))
                      : AnyShapeStyle(.primary.opacity(hovering ? 0.06 : 0)))
        }
        .onHover { inside in withAnimation(Motion.hover) { hovering = inside } }
        .accessibilityElement(children: .combine)
    }

    // Youpdated's own row shows the version running
    @ViewBuilder private var version: some View {
        if row.target.starred {
            Text(model.appVersion).foregroundStyle(.secondary)
        } else if let from = row.from {
            HStack(spacing: 4) {
                Text(from).foregroundStyle(.secondary)
                Image(systemName: "arrow.right").font(.caption).foregroundStyle(.tertiary)
                Text(row.latest).fontWeight(.semibold).foregroundStyle(.tint)
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(String(localized: "You have \(from), \(row.latest) is out"))
        } else {
            Text(row.latest).foregroundStyle(.secondary)
        }
    }

    @ViewBuilder private var status: some View {
        switch row.status {
        case .ok:
            Circle().fill(.green.opacity(0.8)).frame(width: 7, height: 7)
                .help(row.target.lastChecked.map {
                    Feed.checked($0, now: model.currentDate, calendar: model.calendar)
                } ?? "")
                .accessibilityLabel(String(localized: "OK"))
        case .failed(let message):
            Image(systemName: "exclamationmark.triangle.fill")
                .foregroundStyle(.orange)
                .help(message)
                .accessibilityLabel(String(localized: "Failed: \(message)"))
        case .notChecked:
            Image(systemName: "clock")
                .foregroundStyle(.tertiary)
                .help(String(localized: "Not checked yet"))
                .accessibilityLabel(String(localized: "Not checked yet"))
        }
    }
}

/// Additions made without a connection, until they're looked up
struct PendingSection: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        let items = model.sources.pending
        HStack(alignment: .firstTextBaseline) {
            SectionTitle(text: String(localized: "Pending"))
            Spacer()
            Button(String(localized: "Cancel All")) { Task { await model.sources.cancelPending(nil) } }
                .buttonStyle(.hoverLink)
                .font(.callout)
                .padding(.trailing, 10)
        }
        ForEach(items) { PendingRow(item: $0) }
        Divider().padding(.vertical, 8)
    }
}

struct PendingRow: View {
    let item: PendingItem
    @Environment(AppModel.self) private var model
    @State private var hovering = false

    private var isResolving: Bool { model.sources.resolving == item.id }

    private var detail: String {
        if isResolving { return String(localized: "Adding…") }
        if let error = item.error { return error }
        let waiting = model.connection == .online
            ? String(localized: "Waiting to connect") : String(localized: "Waiting for a connection")
        return [item.source.map(SourceStyle.name), waiting].compactMap { $0 }.joined(separator: " · ")
    }

    var body: some View {
        HStack(spacing: 10) {
            IconView(source: item.source ?? "", key: item.value, name: item.display, size: 28)
                .opacity(0.6)
            VStack(alignment: .leading, spacing: 1) {
                Text(item.display).lineLimit(1).truncationMode(.middle)
                HStack(spacing: 4) {
                    if item.error != nil && !isResolving {
                        Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(.orange)
                    }
                    Text(detail).lineLimit(1).help(detail)
                }
                .font(.caption)
                .foregroundStyle(.secondary)
            }
            Spacer(minLength: 8)
            if isResolving {
                ProgressView().controlSize(.small)
            } else {
                if item.error != nil {
                    Button(String(localized: "Retry")) { Task { await model.addPending(item) } }
                        .controlSize(.small)
                        .disabled(model.sources.resolving != nil)
                }
                Button {
                    Task { await model.sources.cancelPending(item) }
                } label: {
                    Image(systemName: "xmark.circle.fill").foregroundStyle(.secondary)
                }
                .buttonStyle(.plain)
                .clickable()
                .help(String(localized: "Cancel"))
                .accessibilityLabel(String(localized: "Cancel adding \(item.display)"))
            }
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 6)
        .background {
            RoundedRectangle(cornerRadius: 8, style: .continuous).fill(.primary.opacity(hovering ? 0.06 : 0))
        }
        .onHover { inside in withAnimation(Motion.hover) { hovering = inside } }
    }
}

/// The version you have: `installed.set`. Only later releases are reported, and Following will show when a new version is out
struct InstalledSheet: View {
    let target: Target
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @State private var version = ""
    @State private var problem: String?
    @State private var saving = false

    private var entered: String { version.trimmingCharacters(in: .whitespaces) }
    private var canSave: Bool { !saving && !entered.isEmpty && entered != target.installed }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 12) {
                IconView(source: target.source, key: target.key, name: target.display, starred: target.starred)
                Text(String(localized: "Installed version of \(target.display)"))
                    .font(.headline)
                    .lineLimit(1)
            }
            Text(String(localized: "Only later releases are reported, and Following will show when a new version is out."))
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            TextField(String(localized: "Version"), text: $version,
                      prompt: Text(verbatim: target.latest?.version.map(Feed.versionText) ?? "1.4.2"))
                .textFieldStyle(.roundedBorder)
                .onSubmit { if canSave { save(entered) } }
            if let problem {
                Label(problem, systemImage: "exclamationmark.triangle.fill")
                    .foregroundStyle(.secondary)
                    .symbolRenderingMode(.multicolor)
                    .fixedSize(horizontal: false, vertical: true)
            }
            HStack {
                if target.installed != nil {
                    Button(String(localized: "Clear")) { save(nil) }
                        .help(String(localized: "Report every new release again"))
                }
                if saving {
                    ProgressView().controlSize(.small)
                }
                Spacer()
                Button(String(localized: "Cancel"), role: .cancel) { dismiss() }
                    .keyboardShortcut(.cancelAction)
                Button(String(localized: "Save")) { save(entered) }
                    .keyboardShortcut(.defaultAction)
                    .disabled(!canSave)
            }
        }
        .padding(20)
        .frame(width: 400)
        .onAppear { version = target.installed ?? "" }
        .onChange(of: version) { problem = nil }
    }

    private func save(_ value: String?) {
        guard !saving, value != "" else { return }
        saving = true
        Task {
            problem = await model.sources.setInstalled(value, for: target)
            saving = false
            if problem == nil { dismiss() }
        }
    }
}

/// In place of Youpdated's entry
struct WatchYoupdatedRow: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        HStack(spacing: 10) {
            IconView(source: "git", key: "", name: "Youpdated", size: 28, starred: true)
            Text(String(localized: "Watch Youpdated for app updates"))
                .foregroundStyle(.secondary)
            Spacer()
            Button(String(localized: "Watch")) { Task { await model.watchSelf() } }
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 6)
    }
}

/// Stop following, optionally forgetting history (`rm --wipe`)
struct RemoveSheet: View {
    let target: Target
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @State private var wipe = false

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 12) {
                IconView(source: target.source, key: target.key, name: target.display, starred: target.starred)
                Text(String(localized: "Stop following \(target.display)?")).font(.headline)
            }
            Toggle(String(localized: "Also forget its history"), isOn: $wipe)
                .toggleStyle(.pointingCheckbox)
                .help(String(localized: "Forgets what it has seen, its updates, and its priority"))
            HStack {
                Spacer()
                Button(String(localized: "Cancel"), role: .cancel) { dismiss() }
                    .keyboardShortcut(.cancelAction)
                Button(String(localized: "Stop Following"), role: .destructive) {
                    Task {
                        await model.sources.remove(target, wipe: wipe)
                        dismiss()
                    }
                }
                .keyboardShortcut(.defaultAction)
            }
        }
        .padding(20)
        .frame(width: 400)
    }
}
