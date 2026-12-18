import AppKit
import Observation
import YoupdatedKit

/// Software Update and What's New: update's release notes, download, check, replace, and relaunch
@MainActor
@Observable
public final class Updater {
    public enum Phase: Equatable {
        case idle
        case downloading(Double?)
        case installing
        case relaunching
        case opened(URL)
        case failed(String)
    }

    /// What's New after an update
    public struct WhatsNew: Equatable {
        public var version: String
        public var notes: String?
        public var page: URL
        public var loading: Bool
    }

    public private(set) var update: AppUpdate?
    public private(set) var release: AppRelease?
    public private(set) var loadingNotes = false
    public private(set) var phase: Phase = .idle
    public private(set) var whatsNew: WhatsNew?
    public private(set) var failedUpdate: String?

    @ObservationIgnored public var quit: () -> Void = { NSApp.terminate(nil) }
    @ObservationIgnored private var work: Task<Void, Never>?
    @ObservationIgnored private let development: Bool
    @ObservationIgnored private let bundle: URL

    public init(
        bundle: URL = Bundle.main.bundleURL,
        development: Bool = Bundle.main.object(forInfoDictionaryKey: "YoupdatedDevelopment") as? Bool ?? false
    ) {
        self.bundle = bundle
        self.development = development
    }

    public var busy: Bool {
        switch phase {
        case .downloading, .installing, .relaunching: true
        default: false
        }
    }

    public var blocker: AppInstall.Blocker? {
        if let blocker = AppInstall.blocker(bundle: bundle, development: development) { return blocker }
        guard !loadingNotes, let update else { return nil }
        guard let release, AppInstall.asset(in: release, version: update.version)?.sha256 != nil else { return .noChecksum }
        return nil
    }

    public func prepare(_ update: AppUpdate, model: AppModel) {
        if self.update?.version != update.version {
            guard !busy else { return }
            self.update = update
            release = nil
            phase = .idle
        } else if case .failed = phase {
            phase = .idle
        }
        guard release == nil, !loadingNotes else { return }
        loadingNotes = true
        Task {
            let found = await Self.lookUp(update.tag, model: model)
            if self.update?.version == update.version { release = found }
            loadingNotes = false
        }
    }

    /// The full notes, when the engine has `app.release` and the config follows Youpdated
    static func lookUp(_ tag: String, model: AppModel) async -> AppRelease? {
        guard let engine = model.engine, model.hello?.ops.contains("app.release") == true else { return nil }
        do {
            return try await engine.appRelease(tag: tag)
        } catch {
            AppLog.shared.write("Update: couldn't look up \(tag): \(error)")
            return nil
        }
    }

    public func install(model: AppModel) {
        guard let update, !busy, !loadingNotes else { return }
        let asset = release.flatMap { AppInstall.asset(in: $0, version: update.version) }
        let inPlace = blocker == nil
        phase = .downloading(nil)
        Task { await model.inbox.mark(true, ids: [update.itemId]) }
        work = Task {
            do {
                let proxy = try AppInstall.connectionProxy(model.privacy?.proxy)
                let source = asset.flatMap { URL(string: $0.url) } ?? update.downloadURL
                let name = AppUpdate.assetName(version: update.version)
                let folder = inPlace ? try Self.workFolder() : try Self.downloadsFolder()
                let destination = inPlace ? folder.appending(path: name) : Self.unique(folder.appending(path: name))
                let file = try await FileDownload.fetch(source, to: destination, proxy: proxy) { [weak self] fraction in
                    self?.phase = .downloading(fraction)
                }
                if let expected = asset?.sha256 {
                    phase = .installing
                    let found = try await Task.detached { try AppInstall.sha256(of: file) }.value
                    guard found == expected else {
                        try? FileManager.default.removeItem(at: file)
                        throw UpdateError(String(localized: "The download doesn't match the release's SHA-256, so it was deleted."))
                    }
                }
                if inPlace {
                    try await replace(with: file, update: update, work: folder, model: model)
                } else {
                    model.defaults.downloadedInstaller = file.path
                    NSWorkspace.shared.open(file)
                    phase = .opened(file)
                }
            } catch is CancellationError {
                phase = .idle
            } catch {
                AppLog.shared.write("Update: \(error)")
                phase = .failed(error.localizedDescription)
            }
        }
    }

    public func cancel() {
        guard case .downloading = phase else { return }
        work?.cancel()
    }

    /// Mounts the .dmg, checks the app, copies it, then quits
    private func replace(with dmg: URL, update: AppUpdate, work: URL, model: AppModel) async throws {
        phase = .installing
        let mount = work.appending(path: "mount")
        try FileManager.default.createDirectory(at: mount, withIntermediateDirectories: true)
        try await Command.run("/usr/bin/hdiutil", ["attach", "-quiet", "-nobrowse", "-readonly", "-noautoopen", "-mountpoint", mount.path, dmg.path])
        let staged = AppInstall.stagedURL(beside: bundle, version: update.version)
        do {
            let app = mount.appending(path: AppInstall.appName)
            if let problem = AppInstall.problem(
                with: app, bundleIdentifier: Bundle.main.bundleIdentifier ?? "", version: update.version) {
                throw UpdateError(problem)
            }
            try await Command.run("/usr/bin/codesign", ["--verify", "--deep", "--strict", app.path])
            try? FileManager.default.removeItem(at: staged)
            try await Command.run("/usr/bin/ditto", [app.path, staged.path])
        } catch {
            try? await Command.run("/usr/bin/hdiutil", ["detach", "-quiet", "-force", mount.path])
            try? FileManager.default.removeItem(at: staged)
            throw error
        }
        try? await Command.run("/usr/bin/hdiutil", ["detach", "-quiet", "-force", mount.path])
        try? FileManager.default.removeItem(at: dmg)

        let script = Process()
        script.executableURL = URL(filePath: "/bin/sh")
        script.arguments = [
            "-c", AppInstall.relaunchScript, "youpdated-update",
            String(ProcessInfo.processInfo.processIdentifier), bundle.path, staged.path, work.path,
        ]
        script.standardInput = FileHandle.nullDevice
        script.standardOutput = FileHandle.nullDevice
        script.standardError = FileHandle.nullDevice
        do {
            try script.run()
        } catch {
            try? FileManager.default.removeItem(at: staged)
            throw error
        }
        model.defaults.pendingUpdate = update.version
        phase = .relaunching
        quit()
    }

    /// At launch: What's New after an update, a failed update's alert
    public func launched(model: AppModel, launchedBefore: Bool) -> LaunchHistory.Outcome {
        let defaults = model.defaults
        let outcome = LaunchHistory.outcome(
            current: model.appVersion, last: defaults.lastVersion, launchedBefore: launchedBefore,
            pending: defaults.pendingUpdate)
        defaults.lastVersion = model.appVersion
        defaults.pendingUpdate = nil
        for leftover in AppInstall.leftovers(beside: bundle) {
            try? FileManager.default.removeItem(at: leftover)
        }
        switch outcome {
        case .updated:
            // the .dmg it opened, now that its app is in place
            if let path = defaults.downloadedInstaller {
                defaults.downloadedInstaller = nil
                Task { _ = try? await NSWorkspace.shared.recycle([URL(filePath: path)]) }
            }
        case .updateFailed(let version):
            failedUpdate = version
        case .nothing:
            break
        }
        return outcome
    }

    public func showWhatsNew(model: AppModel) {
        let version = model.appVersion
        let item = AppUpdate.item(for: version, in: model.inbox.items)
        whatsNew = WhatsNew(
            version: version, notes: item?.body,
            page: item.flatMap { URL(string: $0.url) } ?? AppUpdate.releasePage(version: version), loading: true)
        Task {
            let release = await Self.lookUp(AppUpdate.tag(version: version), model: model)
            guard whatsNew?.version == version else { return }
            if let notes = release?.notes { whatsNew?.notes = notes }
            if let page = release?.url.flatMap(URL.init(string:)) { whatsNew?.page = page }
            whatsNew?.loading = false
        }
    }

    public func dismissFailedUpdate() {
        failedUpdate = nil
    }

    private static func workFolder() throws -> URL {
        let folder = FileManager.default.temporaryDirectory.appending(path: "Youpdated-update-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        return folder
    }

    private static func downloadsFolder() throws -> URL {
        try FileManager.default.url(for: .downloadsDirectory, in: .userDomainMask, appropriateFor: nil, create: true)
    }

    private static func unique(_ url: URL) -> URL {
        var candidate = url
        var index = 2
        let base = url.deletingPathExtension().lastPathComponent
        while FileManager.default.fileExists(atPath: candidate.path) {
            candidate = url.deletingLastPathComponent().appending(path: "\(base) \(index).\(url.pathExtension)")
            index += 1
        }
        return candidate
    }
}

struct UpdateError: LocalizedError {
    let message: String
    init(_ message: String) { self.message = message }
    var errorDescription: String? { message }
}

enum Command {
    static func run(_ path: String, _ arguments: [String]) async throws {
        let process = Process()
        process.executableURL = URL(filePath: path)
        process.arguments = arguments
        let errors = Pipe()
        process.standardInput = FileHandle.nullDevice
        process.standardOutput = FileHandle.nullDevice
        process.standardError = errors
        let status: Int32 = try await withCheckedThrowingContinuation { continuation in
            process.terminationHandler = { continuation.resume(returning: $0.terminationStatus) }
            do {
                try process.run()
            } catch {
                process.terminationHandler = nil
                continuation.resume(throwing: error)
            }
        }
        guard status == 0 else {
            let said = String(decoding: errors.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
                .trimmingCharacters(in: .whitespacesAndNewlines)
            let name = URL(filePath: path).lastPathComponent
            throw UpdateError(said.isEmpty ? String(localized: "\(name) failed (\(status)).") : "\(name): \(said)")
        }
    }
}

final class FileDownload: NSObject, URLSessionDownloadDelegate, @unchecked Sendable {
    private let destination: URL
    private let progress: @MainActor (Double?) -> Void
    private var continuation: CheckedContinuation<URL, Error>?
    private var moved: Result<URL, Error>?
    private let lock = NSLock()

    private init(destination: URL, progress: @escaping @MainActor (Double?) -> Void) {
        self.destination = destination
        self.progress = progress
    }

    @MainActor
    static func fetch(
        _ url: URL, to destination: URL, proxy: [AnyHashable: Any]?, progress: @escaping @MainActor (Double?) -> Void
    ) async throws -> URL {
        let configuration = URLSessionConfiguration.ephemeral
        if let proxy { configuration.connectionProxyDictionary = proxy }
        let delegate = FileDownload(destination: destination, progress: progress)
        let session = URLSession(configuration: configuration, delegate: delegate, delegateQueue: nil)
        defer { session.finishTasksAndInvalidate() }
        let task = session.downloadTask(with: url)
        return try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { continuation in
                delegate.lock.withLock { delegate.continuation = continuation }
                task.resume()
            }
        } onCancel: {
            task.cancel()
        }
    }

    func urlSession(
        _ session: URLSession, downloadTask: URLSessionDownloadTask, didWriteData bytesWritten: Int64,
        totalBytesWritten: Int64, totalBytesExpectedToWrite: Int64
    ) {
        let fraction = totalBytesExpectedToWrite > 0 ? Double(totalBytesWritten) / Double(totalBytesExpectedToWrite) : nil
        let progress = progress
        Task { @MainActor in progress(fraction) }
    }

    func urlSession(_ session: URLSession, downloadTask: URLSessionDownloadTask, didFinishDownloadingTo location: URL) {
        // the file is deleted once this returns
        let result: Result<URL, Error>
        if let http = downloadTask.response as? HTTPURLResponse, !(200..<300).contains(http.statusCode) {
            result = .failure(UpdateError(String(localized: "GitHub answered \(http.statusCode) for the download.")))
        } else {
            do {
                try? FileManager.default.removeItem(at: destination)
                try FileManager.default.moveItem(at: location, to: destination)
                result = .success(destination)
            } catch {
                result = .failure(error)
            }
        }
        lock.withLock { moved = result }
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        let (continuation, moved) = lock.withLock {
            defer { self.continuation = nil }
            return (self.continuation, self.moved)
        }
        if let error {
            let cancelled = (error as? URLError)?.code == .cancelled
            continuation?.resume(throwing: cancelled ? CancellationError() : error)
        } else {
            continuation?.resume(with: moved ?? .failure(URLError(.unknown)))
        }
    }
}
