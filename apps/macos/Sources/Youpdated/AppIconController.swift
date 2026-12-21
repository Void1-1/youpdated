import AppKit
import YoupdatedKit
import YoupdatedUI

@MainActor
final class AppIconController {
    private let model: AppModel
    private var shown: String?

    init(model: AppModel) {
        self.model = model
        for name in [Notification.Name.NSCalendarDayChanged, .NSSystemTimeZoneDidChange, NSLocale.currentLocaleDidChangeNotification] {
            NotificationCenter.default.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated { self?.apply() }
            }
        }
        NSWorkspace.shared.notificationCenter.addObserver(
            forName: NSWorkspace.didWakeNotification, object: nil, queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated { self?.apply() }
        }
        observe()
    }

    private func observe() {
        withObservationTracking {
            apply()
        } onChange: { [weak self] in
            Task { @MainActor in self?.observe() }
        }
    }

    /// A new Dock tile, after the app moves into the Dock
    func reapply() {
        shown = nil
        NSApp.applicationIconImage = nil
        apply()
    }

    private func apply() {
        let name = model.appIcon.assetName(on: CalendarDay(Date()), region: AppIconArt.region)
        guard name != shown else { return }
        let image = name.flatMap { NSImage(named: $0) }
        shown = image == nil ? nil : name
        NSApp.applicationIconImage = image
    }
}
