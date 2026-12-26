import SwiftUI
import YoupdatedKit

/// +: the form, and which config it's for while multiple configs are on
public struct AddPanel: View {
    var large = false
    @Environment(AppModel.self) private var model
    @Environment(WindowState.self) private var window
    @Environment(ConfigsModel.self) private var configs: ConfigsModel?
    @Environment(ConfigWindows.self) private var windows: ConfigWindows?

    public init(large: Bool = false) {
        self.large = large
    }

    public var body: some View {
        let target = large ? model : configs?.model(window.addsTo) ?? model
        VStack(spacing: 0) {
            AddForm(large: large, next: { goOn(from: target) }) { action in leave(target, action) }
                .environment(target)
            if !large, let configs, configs.isOn {
                Divider()
                HStack(spacing: 8) {
                    FollowInPicker(selected: target.add.isForNewConfig ? nil : target, configs: configs) { choose($0, from: target, configs) }
                    Spacer()
                }
                .controlSize(.small)
                .padding(.horizontal, 16)
                .padding(.vertical, 10)
            }
        }
        .onDisappear { if target !== model { target.add.reset() } }
    }

    private func choose(_ new: AppModel?, from old: AppModel, _ configs: ConfigsModel) {
        old.add.isForNewConfig = new == nil
        guard let new, new !== old else { return }
        guard configs.addable.contains(where: { $0 === new }) else {
            windows?.carry(draft(old), from: model, window, to: new, configs)
            return
        }
        let add = old.add, text = add.text, source = add.chosen, priority = add.priority, installed = add.installed
        add.reset()
        window.addsTo = new.id
        new.add.restore(text, source: source, priority: priority, installed: installed)
    }

    private func draft(_ model: AppModel) -> Draft {
        .add(text: model.add.text, source: model.add.chosen, name: model.add.preview?.display,
             priority: model.add.priority, installed: model.add.installed)
    }

    /// To the New Config sheet, which follows it in the config it makes
    private func goOn(from target: AppModel) {
        guard let configs else { return }
        windows?.carry(draft(target), from: model, window, to: nil, configs)
    }

    private func leave(_ target: AppModel, _ action: (WindowState) -> Void) {
        window.showsAdd = false
        guard target !== model, let windows else { return action(window) }
        target.add.reset()
        windows.open(target)
        action(windows.state(target))
    }
}

/// Paste or type, see the card as it will look in the feed, then Follow
struct AddForm: View {
    var large = false
    var next: () -> Void = {}
    let leave: ((WindowState) -> Void) -> Void

    @Environment(AppModel.self) private var model
    @Environment(WindowState.self) private var window
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @FocusState private var focused: Bool

    var body: some View {
        @Bindable var add = model.add
        VStack(alignment: .leading, spacing: 12) {
            Text(large ? String(localized: "Paste a link to anything you want to follow") : String(localized: "Paste a link or name"))
                .font(large ? .title3.weight(.semibold) : .headline)
            TextField(String(localized: "Link or name"), text: $add.text)
                .textFieldStyle(.roundedBorder)
                .controlSize(large ? .large : .regular)
                .focused($focused)
                .onSubmit { follow() }

            if !add.choices.isEmpty {
                SourceChoices(choices: add.choices, chosen: add.chosen) { source in
                    Task { await add.pick(source) }
                }
                .transition(.opacity)
            }

            preview(add)
                .animation(Motion.fade, value: add.flow)

            if add.takesInstalled {
                TextField(String(localized: "Installed version"), text: $add.installed,
                          prompt: Text(String(localized: "Installed version (optional)")))
                    .textFieldStyle(.roundedBorder)
                    .onSubmit { follow() }
                    .help(String(localized: "The version you have. Only later releases are reported."))
                    .transition(.opacity)
            }

            HStack(spacing: 12) {
                if !large {
                    Button(String(localized: "Import a File…")) {
                        leave { $0.choosesImport = true }
                    }
                    .buttonStyle(.hoverLink)
                    .fixedSize()
                }
                Spacer(minLength: 0)
                if (add.preview != nil && !add.alreadyWatching) || add.waitsForConnection {
                    PriorityMenu(priority: add.priority, showsName: true) { add.priority = $0 }
                        .transition(.opacity)
                }
                if let preview = add.preview, add.alreadyWatching {
                    Button(String(localized: "Show in Following")) {
                        leave { $0.showInFollowing(TargetKey(source: preview.source, key: preview.key), model: model) }
                    }
                    .keyboardShortcut(.defaultAction)
                } else {
                    Button(add.isForNewConfig ? String(localized: "Continue…")
                           : add.waitsForConnection ? String(localized: "Follow Later") : String(localized: "Follow")) { follow() }
                        .buttonStyle(.borderedProminent)
                        .clickable()
                        .keyboardShortcut(.defaultAction)
                        .disabled(!add.canFollow)
                }
            }
        }
        .padding(large ? 20 : 16)
        .frame(width: large ? nil : 340)
        .frame(maxWidth: large ? .infinity : nil)
        .pointingButtons()
        .animation(Motion.expand(reduceMotion), value: add.choices)
        .animation(Motion.expand(reduceMotion), value: add.takesInstalled)
        .onAppear { focused = true }
        .onChange(of: add.flow) { _, flow in
            if case .added = flow {
                window.showsAdd = false
                add.reset()
            }
        }
    }

    private func follow() {
        guard model.add.canFollow else { return }
        if model.add.isForNewConfig { return next() }
        Task { await model.add.follow() }
    }

    private var waiting: some View {
        Label(model.connection == .offline
              ? String(localized: "You're offline. It will be added when you're back online.")
              : String(localized: "Couldn't connect to look this up. It will be added once properly connected."),
              systemImage: "wifi.slash")
            .font(.callout)
            .foregroundStyle(.secondary)
            .fixedSize(horizontal: false, vertical: true)
    }

    @ViewBuilder private func preview(_ add: AddModel) -> some View {
        switch add.flow {
        case .ready(_, let preview), .adding(_, let preview):
            VStack(alignment: .leading, spacing: 6) {
                PreviewCard(preview: preview)
                if add.waitsForConnection {
                    waiting
                } else if let error = preview.fetchError {
                    Label(error, systemImage: "exclamationmark.triangle")
                        .font(.caption)
                        .foregroundStyle(.orange)
                        .lineLimit(2)
                }
            }
        case .unplaced:
            waiting
        case .failed(_, let message):
            Label(message, systemImage: "questionmark.circle")
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        default:
            if add.isLooking {
                HStack {
                    Spacer()
                    ProgressView().controlSize(.small)
                    Spacer()
                }
                .frame(height: 64)
            }
        }
    }
}

private struct SourceChoices: View {
    let choices: [String]
    let chosen: String?
    let pick: (String) -> Void
    @State private var redraws = 0

    var body: some View {
        ViewThatFits(in: .horizontal) {
            Picker(String(localized: "Source"), selection: Binding(
                get: { chosen },
                set: { source in if let source { pick(source) } }
            )) {
                ForEach(choices, id: \.self) { source in
                    Text(SourceStyle.name(source)).tag(String?.some(source))
                }
            }
            .pickerStyle(.segmented)
            .labelsHidden()

            WrappingRows(spacing: 6) {
                ForEach(choices, id: \.self) { source in
                    Toggle(SourceStyle.name(source), isOn: Binding(
                        get: { chosen == source },
                        set: { isOn in if isOn { pick(source) } else { redraws += 1 } }
                    ))
                    .toggleStyle(.button)
                    .clickable()
                }
            }
            .id(redraws)
            .accessibilityElement(children: .contain)
            .accessibilityLabel(String(localized: "Source"))
        }
    }
}

private struct WrappingRows: Layout {
    var spacing: CGFloat

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        arrange(subviews, width: proposal.width ?? .infinity).size
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        let frames = arrange(subviews, width: bounds.width).frames
        for (subview, frame) in zip(subviews, frames) {
            subview.place(at: CGPoint(x: bounds.minX + frame.minX, y: bounds.minY + frame.minY),
                          proposal: ProposedViewSize(frame.size))
        }
    }

    private func arrange(_ subviews: Subviews, width: CGFloat) -> (frames: [CGRect], size: CGSize) {
        var frames: [CGRect] = []
        var size = CGSize.zero
        var origin = CGPoint.zero
        var rowHeight: CGFloat = 0
        for subview in subviews {
            var fitted = subview.sizeThatFits(.unspecified)
            fitted.width = min(fitted.width, width)
            if origin.x > 0, origin.x + fitted.width > width + 0.5 {
                origin = CGPoint(x: 0, y: origin.y + rowHeight + spacing)
                rowHeight = 0
            }
            frames.append(CGRect(origin: origin, size: fitted))
            size.width = max(size.width, origin.x + fitted.width)
            rowHeight = max(rowHeight, fitted.height)
            size.height = origin.y + rowHeight
            origin.x += fitted.width + spacing
        }
        return (frames, size)
    }
}

/// The card as it would appear
struct PreviewCard: View {
    let preview: PreviewReply
    @Environment(AppModel.self) private var model

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            IconView(source: preview.source, key: preview.key, name: preview.display)
            VStack(alignment: .leading, spacing: 3) {
                Text(preview.display).font(.headline).lineLimit(1)
                if let newest = preview.newest {
                    HStack(spacing: 4) {
                        Text(newest.version.map(Feed.versionText) ?? newest.title)
                            .lineLimit(1)
                        if let published = newest.published {
                            Text("· \(Feed.time(published, times: model.viewOptions.times, now: model.currentDate, calendar: model.calendar))")
                                .foregroundStyle(.secondary)
                        }
                    }
                }
                Text(SourceLabel.label(source: preview.source, key: preview.key))
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            Spacer(minLength: 0)
        }
        .padding(12)
        .cardSurface()
    }
}
