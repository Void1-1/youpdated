import AppKit
import SwiftUI
import YoupdatedKit

/// The first launch's welcome screens.  Settings → About to reopen it
public struct WelcomeView: View {
    enum Page: Int, CaseIterable {
        case welcome, basics, setup, more
    }

    @Environment(AppModel.self) private var model
    @Environment(\.dismissWindow) private var dismissWindow
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var page = Page.welcome
    private let start: () -> Void

    public init(page: Int = 0, start: @escaping () -> Void) {
        _page = State(initialValue: Page(rawValue: page) ?? .welcome)
        self.start = start
    }

    public var body: some View {
        VStack(spacing: 0) {
            Group {
                switch page {
                case .welcome: WelcomePage()
                case .basics: BasicsPage()
                case .setup: SetupPage()
                case .more: MorePage()
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
            .padding(.horizontal, 36)
            .padding(.top, 28)
            .transition(.opacity)
            .id(page)
            Divider()
            HStack {
                PageDots(count: Page.allCases.count, current: page.rawValue)
                Spacer()
                if page != .welcome {
                    Button(String(localized: "Back")) { go(-1) }
                }
                if page == .more {
                    Button(String(localized: "Start Following")) {
                        dismissWindow(id: WindowID.welcome)
                        start()
                    }
                    .keyboardShortcut(.defaultAction)
                } else {
                    Button(String(localized: "Continue")) { go(1) }
                        .keyboardShortcut(.defaultAction)
                }
            }
            .padding(16)
        }
        .pointingButtons()
        .background { arrowKeys }
        .frame(width: 560, height: 520)
    }

    private var arrowKeys: some View {
        ZStack {
            Button { go(-1) } label: { EmptyView() }
                .keyboardShortcut(.leftArrow, modifiers: [])
                .disabled(page == .welcome)
            Button { go(1) } label: { EmptyView() }
                .keyboardShortcut(.rightArrow, modifiers: [])
                .disabled(page == .more)
        }
        .frame(width: 0, height: 0)
        .opacity(0)
        .accessibilityHidden(true)
    }

    private func go(_ step: Int) {
        guard let next = Page(rawValue: page.rawValue + step) else { return }
        withAnimation(reduceMotion ? nil : .easeInOut(duration: 0.2)) { page = next }
    }
}

private struct PageDots: View {
    let count: Int
    let current: Int

    var body: some View {
        HStack(spacing: 6) {
            ForEach(0..<count, id: \.self) { index in
                Circle()
                    .fill(index == current ? AnyShapeStyle(Color.accentColor) : AnyShapeStyle(.quaternary))
                    .frame(width: 7, height: 7)
            }
        }
        .accessibilityElement()
        .accessibilityLabel(String(localized: "Page \(current + 1) of \(count)"))
    }
}

private struct WelcomeRow: View {
    let symbol: String
    let title: String
    let detail: String

    var body: some View {
        HStack(alignment: .top, spacing: 14) {
            Image(systemName: symbol)
                .font(.system(size: 22))
                .foregroundStyle(Color.accentColor)
                .symbolRenderingMode(.hierarchical)
                .frame(width: 30)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(.headline)
                Text(detail)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .accessibilityElement(children: .combine)
    }
}

private struct PageTitle: View {
    let title: String
    var subtitle: String?

    var body: some View {
        VStack(spacing: 6) {
            Text(title).font(.largeTitle.bold())
            if let subtitle {
                Text(subtitle).font(.title3).foregroundStyle(.secondary)
            }
        }
        .multilineTextAlignment(.center)
        .frame(maxWidth: .infinity)
    }
}

private struct WelcomePage: View {
    var body: some View {
        VStack(spacing: 22) {
            Image(nsImage: NSApp.applicationIconImage)
                .resizable()
                .frame(width: 84, height: 84)
                .accessibilityHidden(true)
            PageTitle(
                title: String(localized: "Welcome to Youpdated"),
                subtitle: String(localized: "A simple update tracker for games, apps, packages and more."))
            VStack(alignment: .leading, spacing: 16) {
                WelcomeRow(
                    symbol: "square.stack.3d.up",
                    title: String(localized: "Follow almost anything"),
                    detail: String(localized: "GitHub releases, Steam games, YouTube channels, blogs and feeds, apps, and packages from npm, PyPI, Homebrew, and more."))
                WelcomeRow(
                    symbol: "bell.badge",
                    title: String(localized: "Updates notify you"),
                    detail: String(localized: "Youpdated runs checks from the menu bar and puts what's new in one feed, with any release notes."))
                WelcomeRow(
                    symbol: "lock.shield",
                    title: String(localized: "Private by design"),
                    detail: String(localized: "No account or analytics. Nothing leaves your Mac except the requests to what you follow."))
            }
        }
    }
}

private struct BasicsPage: View {
    var body: some View {
        VStack(spacing: 22) {
            PageTitle(title: String(localized: "How it works"))
            VStack(alignment: .leading, spacing: 16) {
                WelcomeRow(
                    symbol: "plus.circle",
                    title: String(localized: "Follow something"),
                    detail: String(localized: "Click ＋ or press ⌘N, then paste a link or type a package name. You can also drop a link on the menu bar icon, or choose Watch with Youpdated from the Services menu."))
                WelcomeRow(
                    symbol: "list.bullet.rectangle",
                    title: String(localized: "Read what's new"),
                    detail: String(localized: "Updates lists what's new, newest first. Click one for its notes, and to mark it read. Following lists all the sources you follow."))
                WelcomeRow(
                    symbol: "flag",
                    title: String(localized: "Choose what matters"),
                    detail: String(localized: "High priority sources get their own notifications, and Low is listed without one. Filters… to skip update types you don't want."))
                WelcomeRow(
                    symbol: "menubar.rectangle",
                    title: String(localized: "From the menu bar"),
                    detail: String(localized: "The icon displays a count of what's new. Its menu has some of the latest updates, Check Now, and Pause."))
            }
        }
    }
}

private struct SetupPage: View {
    @Environment(AppModel.self) private var model
    @Environment(LoginItem.self) private var loginItem
    @Environment(NotificationPermission.self) private var notifications

    var body: some View {
        VStack(spacing: 22) {
            PageTitle(
                title: String(localized: "Basic preferences"),
                subtitle: String(localized: "You can change these anytime in Settings."))
            Form {
                Toggle(isOn: Binding(get: { loginItem.enabled }, set: { loginItem.set($0) })) {
                    Text(String(localized: "Start at login"))
                    Text(String(localized: "Checks only run while Youpdated is open."))
                }
                LabeledContent {
                    switch notifications.status {
                    case .authorized, .provisional, .ephemeral:
                        Label(String(localized: "Allowed"), systemImage: "checkmark.circle.fill")
                            .foregroundStyle(.secondary)
                    case .denied:
                        Button(String(localized: "Open System Settings…")) { notifications.openSystemSettings() }
                    default:
                        Button(String(localized: "Allow…")) { Task { await notifications.request() } }
                    }
                } label: {
                    Text(String(localized: "Notifications"))
                    Text(String(localized: "For high-priority updates, and summaries."))
                }
                LabeledContent {
                    if model.status?.selfWatch == .watching {
                        Label(String(localized: "Watching"), systemImage: "checkmark.circle.fill")
                            .foregroundStyle(.secondary)
                    } else {
                        Button(String(localized: "Watch")) { Task { await model.watchSelf() } }
                    }
                } label: {
                    Text(String(localized: "Updates to Youpdated"))
                    Text(String(localized: "Follow Youpdated's own releases, so it can let you know about new versions."))
                }
                Toggle(isOn: Binding(
                    get: { model.settings.showIcons },
                    set: { on in Task { await model.update(SettingsPatch(showIcons: on)) } }
                )) {
                    Text(String(localized: "Show icons"))
                    Text(String(localized: "Display sources' pictures and icons, fetched through your proxy settings."))
                }
                .disabled(!model.icons.isAvailable)
            }
            .formStyle(.grouped)
            .toggleStyle(.pointingSwitch)
            .scrollDisabled(true)
        }
        .task { await notifications.refresh() }
        .onAppear { loginItem.refresh() }
    }
}

private struct MorePage: View {
    var body: some View {
        VStack(spacing: 20) {
            PageTitle(
                title: String(localized: "You're all set"),
                subtitle: String(localized: "Some quick links to get started"))
            HStack(alignment: .top, spacing: 28) {
                VStack(alignment: .leading, spacing: 8) {
                    Text(String(localized: "Learn more")).font(.headline)
                    Link(String(localized: "Documentation"), destination: Links.docs)
                        .buttonStyle(.hoverLink)
                    Link(String(localized: "Using the Mac app"), destination: Links.macApp)
                        .buttonStyle(.hoverLink)
                    Link(String(localized: "Configuration"), destination: Links.configuration)
                        .buttonStyle(.hoverLink)
                    Link(String(localized: "Privacy"), destination: Links.privacy)
                        .buttonStyle(.hoverLink)
                }
                VStack(alignment: .leading, spacing: 8) {
                    Text(String(localized: "Made by")).font(.headline)
                    ContributorList()
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            Spacer(minLength: 0)
            StarCard()
                .padding(.bottom, 18)
        }
        .frame(maxHeight: .infinity)
    }
}

struct StarCard: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        if !model.hidesSelfWatchSuggestions {
            HStack(spacing: 10) {
                Image(systemName: "star.fill")
                    .foregroundStyle(.yellow)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 1) {
                    Text(String(localized: "Enjoying Youpdated?"))
                    Text(String(localized: "A star on GitHub helps other people find it."))
                        .foregroundStyle(.secondary)
                }
                Spacer(minLength: 8)
                Link(destination: Links.repository) {
                    GitHubLabel(title: String(localized: "Star on GitHub"))
                }
                .buttonStyle(.hoverLink)
                .fixedSize()
            }
            .font(.callout)
        }
    }
}

/// The people in apps/shared/contributors.json, each linking their GitHub profile
struct ContributorList: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            ForEach(Contributors.all) { person in
                HStack(spacing: 10) {
                    picture(person)
                        .frame(width: 26, height: 26)
                        .clipShape(Circle())
                        .accessibilityHidden(true)
                        .task(id: model.icons.showsAvatars) { await model.icons.loadAvatar(person.github) }
                    VStack(alignment: .leading, spacing: 0) {
                        Link(person.name, destination: person.profile)
                            .buttonStyle(.hoverLink)
                        Text(person.role).font(.caption).foregroundStyle(.secondary)
                    }
                }
                .help("github.com/\(person.github)")
            }
        }
    }

    /// Their GitHub picture with Settings → View → Show icons
    @ViewBuilder
    private func picture(_ person: Contributors.Person) -> some View {
        if model.icons.showsAvatars, let data = model.icons.avatars[person.github], let image = NSImage(data: data) {
            Image(nsImage: image).resizable().interpolation(.high).scaledToFill()
        } else {
            Text(Monogram.initials(person.name))
                .font(.caption.weight(.semibold))
                .foregroundStyle(.white)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(Color.accentColor)
        }
    }
}
