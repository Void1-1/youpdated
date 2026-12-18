import SwiftUI
import YoupdatedKit
import YoupdatedUI

@main
struct YoupdatedApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var delegate

    var body: some Scene {
        Window(String(localized: "Youpdated"), id: WindowID.main) {
            AppWindowView()
                .environment(delegate.model)
                .environment(delegate.router.window)
                .environment(delegate.updater)
        }
        .defaultSize(width: 560, height: 720)
        .windowToolbarStyle(.unified)
        .defaultLaunchBehavior(.suppressed)
        .commands {
            WindowCommands(model: delegate.model, window: delegate.router.window) { delegate.router.open() }
        }

        Window(String(localized: "Software Update"), id: WindowID.update) {
            UpdateWindowView()
                .environment(delegate.model)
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
            WelcomeView { delegate.startFollowing() }
                .environment(delegate.model)
                .environment(delegate.loginItem)
                .environment(delegate.notificationPermission)
        }
        .windowResizability(.contentSize)
        .windowStyle(.hiddenTitleBar)
        .defaultLaunchBehavior(.suppressed)
        .restorationBehavior(.disabled)

        Settings {
            SettingsView()
                .environment(delegate.model)
                .environment(delegate.updater)
                .environment(delegate.loginItem)
                .environment(delegate.notificationPermission)
                .environment(delegate.removal)
        }
    }
}
