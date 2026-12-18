import SwiftUI
import YoupdatedKit

/// +: paste or type, see the card as it will look in the feed, then Follow
public struct AddPanel: View {
    var large = false

    public init(large: Bool = false) {
        self.large = large
    }

    @Environment(AppModel.self) private var model
    @Environment(WindowState.self) private var window
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @FocusState private var focused: Bool

    public var body: some View {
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
                        window.showsAdd = false
                        window.choosesImport = true
                    }
                    .buttonStyle(.hoverLink)
                    .fixedSize()
                }
                Spacer(minLength: 0)
                if add.preview.map({ !$0.alreadyWatching }) == true || add.waitsForConnection {
                    PriorityMenu(priority: add.priority, showsName: true) { add.priority = $0 }
                        .transition(.opacity)
                }
                if let preview = add.preview, preview.alreadyWatching {
                    Button(String(localized: "Show in Following")) {
                        window.showsAdd = false
                        window.showInFollowing(TargetKey(source: preview.source, key: preview.key), model: model)
                    }
                    .keyboardShortcut(.defaultAction)
                } else {
                    Button(add.waitsForConnection ? String(localized: "Follow Later") : String(localized: "Follow")) { follow() }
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
