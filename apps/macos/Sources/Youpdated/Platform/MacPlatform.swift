import AppKit
import LocalAuthentication
import Observation
import Security
import ServiceManagement
import WidgetKit
import YoupdatedKit
import YoupdatedUI

/// `AppPlatform` on macOS
@MainActor
final class MacPlatform: AppPlatform {
    let notifications = Notifications()

    func post(_ notifications: [NotificationContent]) {
        self.notifications.post(notifications)
    }

    func schedule(_ notifications: [NotificationContent], at date: Date) {
        self.notifications.post(notifications, at: date)
    }

    func withdraw(itemIds: [String], config: ConfigName) {
        notifications.withdraw(itemIds: itemIds, config: config)
    }

    func storedKey(for config: ConfigName) -> String? {
        Keychain.read(.key(config))
    }

    func storeKey(_ key: String?, for config: ConfigName) {
        if let key {
            Keychain.write(key, as: .key(config))
        } else {
            Keychain.delete(.key(config))
        }
    }

    func authenticate(reason: String) async -> Bool {
        let context = LAContext()
        var error: NSError?
        guard context.canEvaluatePolicy(.deviceOwnerAuthentication, error: &error) else { return false }
        return await withCheckedContinuation { continuation in
            context.evaluatePolicy(.deviceOwnerAuthentication, localizedReason: reason) { ok, _ in
                continuation.resume(returning: ok)
            }
        }
    }

    func open(_ url: URL) {
        NSWorkspace.shared.open(url)
    }

    func idleTime() -> TimeInterval {
        CGEventSource.secondsSinceLastEventType(.hidSystemState, eventType: CGEventType(rawValue: ~0)!)
    }

    func snapshotWritten() {
        WidgetCenter.shared.reloadAllTimelines()
    }

    /// In the app group, for the widget
    var snapshotURL: URL? {
        guard let group = ShareQueue.appGroup(),
              let container = FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: group)
        else { return nil }
        return container.appending(path: WidgetSnapshot.fileName)
    }
}

/// Tells the models when their configs change, and the list when one is added, renamed, or removed
@MainActor
final class ConfigWatcher {
    private var sources: [String: DispatchSourceFileSystemObject] = [:]
    /// Each open config's file, and when it was last changed
    private var files: [String: Date?] = [:]
    private var pending: Task<Void, Never>?
    var changed: ((_ path: String) -> Void)?
    var listChanged: (() -> Void)?

    func watch(_ paths: [String]) {
        let wanted = Set(paths)
        files = files.filter { wanted.contains($0.key) }
        for path in wanted where files[path] == nil {
            files[path] = .some(Self.modification(path))
        }
        var folders = Set(paths.map { ($0 as NSString).deletingLastPathComponent })
        for folder in folders where (folder as NSString).lastPathComponent == "configs" {
            folders.insert((folder as NSString).deletingLastPathComponent)
        }
        for (folder, source) in sources where !folders.contains(folder) {
            source.cancel()
            sources[folder] = nil
        }
        for folder in folders where sources[folder] == nil { sources[folder] = open(folder) }
    }

    private func open(_ folder: String) -> DispatchSourceFileSystemObject? {
        let descriptor = Darwin.open(folder, O_EVTONLY)
        guard descriptor >= 0 else { return nil }
        let source = DispatchSource.makeFileSystemObjectSource(fileDescriptor: descriptor, eventMask: [.write, .rename, .delete], queue: .main)
        source.setEventHandler { [weak self] in
            MainActor.assumeIsolated { self?.check() }
        }
        source.setCancelHandler { close(descriptor) }
        source.resume()
        return source
    }

    private func check() {
        for (path, before) in files {
            let now = Self.modification(path)
            if now != before {
                files[path] = .some(now)
                changed?(path)
            }
        }
        // A save is several events
        pending?.cancel()
        pending = Task { [weak self] in
            try? await Task.sleep(for: .milliseconds(300))
            if !Task.isCancelled { self?.listChanged?() }
        }
    }

    private static func modification(_ path: String) -> Date? {
        (try? FileManager.default.attributesOfItem(atPath: path))?[.modificationDate] as? Date
    }
}
