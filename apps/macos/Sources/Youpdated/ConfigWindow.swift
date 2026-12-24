import AppKit
import SwiftUI
import YoupdatedKit
import YoupdatedUI

/// A window with configs' tabs
struct ConfigWindowView: View {
    let id: TabLayout.Window.ID?
    let configs: ConfigsModel
    let router: Router
    let updater: Updater
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        if let id, let window = router.windows.layout.window(id), let model = router.windows.shown(window, configs) {
            let combined = window.combined && configs.canCombine
            AppWindowView()
                .safeAreaInset(edge: .top, spacing: 0) {
                    if configs.isOn { ConfigTabBar(window: window) }
                }
                .environment(\.combined, combined ? configs.addable : nil)
                .environment(model)
                .environment(\.combinedWindow, combined ? id : nil)
                .environment(router.windows.state(model, in: combined ? id : nil))
                .environment(updater)
                .environment(configs)
                .environment(router.windows)
                .navigationTitle(combined ? String(localized: "Combined") : configs.title(model))
                .background { WindowBridge(id: id, router: router) }
        } else {
            Color.clear.onAppear { dismiss() }
        }
    }
}

private struct WindowBridge: NSViewRepresentable {
    let id: TabLayout.Window.ID
    let router: Router

    func makeNSView(context: Context) -> Bridge { Bridge(id: id, router: router) }
    func updateNSView(_ view: Bridge, context: Context) {}

    final class Bridge: NSView {
        private let id: TabLayout.Window.ID
        private weak var router: Router?
        private var observers: [NSObjectProtocol] = []

        init(id: TabLayout.Window.ID, router: Router) {
            self.id = id
            self.router = router
            super.init(frame: .zero)
        }

        @available(*, unavailable)
        required init?(coder: NSCoder) { fatalError("not from a nib") }

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            for observer in observers { NotificationCenter.default.removeObserver(observer) }
            observers = []
            guard let window else { return }
            // Using custom tabs
            window.tabbingMode = .disallowed
            router?.attach(window, id)
            observe(NSWindow.didBecomeKeyNotification) { router, _, id in router.becameKey(id) }
            observe(NSWindow.willCloseNotification) { router, window, id in
                router.keepFrame(of: window)
                router.closed(id)
            }
            observe(NSWindow.didMoveNotification) { router, window, _ in router.keepFrame(of: window) }
            observe(NSWindow.didEndLiveResizeNotification) { router, window, _ in router.keepFrame(of: window) }
        }

        private func observe(_ name: Notification.Name, _ handle: @escaping @MainActor (Router, NSWindow, TabLayout.Window.ID) -> Void) {
            observers.append(NotificationCenter.default.addObserver(forName: name, object: window, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated {
                    guard let self, let router = self.router, let window = self.window else { return }
                    handle(router, window, self.id)
                }
            })
        }
    }
}
