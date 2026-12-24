import Foundation
import Testing
import YoupdatedKit
@testable import YoupdatedUI

private struct NoEngine: Error {}

@MainActor
private final class NoPlatform: AppPlatform {
    func post(_ notifications: [NotificationContent]) {}
    func schedule(_ notifications: [NotificationContent], at date: Date) {}
    func withdraw(itemIds: [String], config: ConfigName) {}
    func storedKey(for config: ConfigName) -> String? { nil }
    func storeKey(_ key: String?, for config: ConfigName) {}
    func authenticate(reason: String) async -> Bool { false }
    func open(_ url: URL) {}
    func idleTime() -> TimeInterval { 0 }
    var snapshotURL: URL? { nil }
    func snapshotWritten() {}
}

@MainActor
@Suite struct ConfigWindowsTests {
    let model = AppModel(
        launch: { throw NoEngine() }, platform: NoPlatform(),
        defaults: AppDefaults(UserDefaults(suiteName: "ConfigWindowsTests")!), appVersion: "1.0.0")

    /// Its tab can be in another window at the same time, which would show the same sheet
    @Test func aCombinedWindowHasItsOwnState() {
        let windows = ConfigWindows()
        windows.layout.place([model.id, UUID()])
        let combined = windows.layout.front!.id
        #expect(windows.layout.separate(model.id, order: []) != nil)
        windows.layout.setCombined(true, in: combined)

        let tab = windows.state(model), other = windows.state(model, in: combined)
        #expect(tab !== other)
        tab.showsAdd = true
        #expect(!other.showsAdd)
        #expect(windows.state(model, in: combined) === other && windows.state(model, in: nil) === tab)

        windows.layout.closeWindow(combined)
        #expect(windows.state(model, in: combined) !== other)
    }
}
