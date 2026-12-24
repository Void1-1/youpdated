import SwiftUI
import YoupdatedKit
import YoupdatedUI

@main
struct YoupdatedApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var delegate

    var body: some Scene {
        WindowGroup(String(localized: "Youpdated"), id: WindowID.main, for: TabLayout.Window.ID.self) { $id in
            ConfigWindowView(id: id, configs: delegate.configs, router: delegate.router, updater: delegate.updater)
        }
        .defaultSize(width: 560, height: 720)
        .windowToolbarStyle(.unified)
        .defaultLaunchBehavior(.suppressed)
        .restorationBehavior(.disabled)
        .commands {
            WindowCommands(configs: delegate.configs, windows: delegate.router.windows)
        }

        Window(String(localized: "Software Update"), id: WindowID.update) {
            PrimaryConfig(configs: delegate.configs) { UpdateWindowView() }
                .environment(delegate.updater)
        }
        .defaultSize(UpdateWindow.size)
        .windowResizability(.contentMinSize)
        .defaultLaunchBehavior(.suppressed)
        .restorationBehavior(.disabled)

        Window(String(localized: "What's New"), id: WindowID.whatsNew) {
            WhatsNewView()
                .environment(delegate.updater)
        }
        .defaultSize(UpdateWindow.size)
        .windowResizability(.contentMinSize)
        .defaultLaunchBehavior(.suppressed)
        .restorationBehavior(.disabled)

        Window(String(localized: "Welcome to Youpdated"), id: WindowID.welcome) {
            PrimaryConfig(configs: delegate.configs) { WelcomeView { delegate.startFollowing() } }
                .environment(delegate.loginItem)
                .environment(delegate.notificationPermission)
        }
        .windowResizability(.contentSize)
        .windowStyle(.hiddenTitleBar)
        .defaultLaunchBehavior(.suppressed)
        .restorationBehavior(.disabled)

        Settings {
            PrimaryConfig(configs: delegate.configs) { SettingsView() }
                .environment(delegate.configs)
                .environment(delegate.router.windows)
                .environment(delegate.updater)
                .environment(delegate.loginItem)
                .environment(delegate.notificationPermission)
                .environment(delegate.removal)
        }
        .defaultSize(SettingsView.size)
        .windowResizability(.contentMinSize)
    }
}

private struct PrimaryConfig<Content: View>: View {
    let configs: ConfigsModel
    @ViewBuilder let content: Content

    var body: some View {
        content.environment(configs.primary)
    }
}
