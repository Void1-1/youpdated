import Foundation
import os

/// Settings → Advanced → Save diagnostic logs: errors in `~/Library/Logs/Youpdated/app.log` for attaching to a bug report
public final class AppLog: @unchecked Sendable {
    public static let shared = AppLog()

    /// Started over past this
    static let limit = 256 * 1024
    static let enabledKey = "diagnosticLog"

    public let file: URL
    private let defaults: UserDefaults
    private let home: String
    private let lock = NSLock()
    private static let fallback = Logger(subsystem: "Youpdated", category: "log")

    public init(
        folder: URL = FileManager.default.homeDirectoryForCurrentUser.appending(path: "Library/Logs/Youpdated"),
        defaults: UserDefaults = .standard,
        home: String = NSHomeDirectory()
    ) {
        file = folder.appending(path: "app.log")
        self.defaults = defaults
        self.home = home
    }

    public var enabled: Bool {
        get { defaults.bool(forKey: Self.enabledKey) }
        set { defaults.set(newValue, forKey: Self.enabledKey) }
    }

    public var exists: Bool { FileManager.default.fileExists(atPath: file.path) }

    public func write(_ message: String) {
        guard enabled else { return }
        let stamp = Date.now.formatted(.iso8601.year().month().day().time(includingFractionalSeconds: false).timeZone(separator: .colon))
        let entry = Data("\(stamp) \(Self.redact(message, home: home))\n".utf8)
        lock.lock()
        defer { lock.unlock() }
        do {
            try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
            let size = (try? FileManager.default.attributesOfItem(atPath: file.path)[.size] as? Int) ?? 0
            if size > Self.limit {
                try FileManager.default.removeItem(at: file)
            }
            if !FileManager.default.fileExists(atPath: file.path) {
                FileManager.default.createFile(atPath: file.path, contents: nil, attributes: [.posixPermissions: 0o600])
            }
            let handle = try FileHandle(forWritingTo: file)
            defer { try? handle.close() }
            try handle.seekToEnd()
            try handle.write(contentsOf: entry)
        } catch {
            Self.fallback.error("no diagnostic log: \(error.localizedDescription, privacy: .public)")
        }
    }

    // An address: scheme, login, host and path, query, fragment
    private static let address = try! NSRegularExpression(
        pattern: ##"(?<![A-Za-z0-9+.\-])([A-Za-z][A-Za-z0-9+.\-]{0,31}://)(?:[^\s/?#@"'<>]*@)?([^\s?#"'<>]*)(\?[^\s#"'<>]*)?(#[^\s"'<>]*)?"##
    )

    /// `message` as kept in a log: addresses without a login, query, or fragment, which can hold
    /// tokens, and the home folder as `~`
    public static func redact(_ message: String, home: String) -> String {
        let text = message as NSString
        var out = ""
        var last = 0
        for match in address.matches(in: message, range: NSRange(location: 0, length: text.length)) {
            out += text.substring(with: NSRange(location: last, length: match.range.location - last))
            out += text.substring(with: match.range(at: 1)) + text.substring(with: match.range(at: 2))
            if match.range(at: 3).location != NSNotFound { out += "?…" }
            if match.range(at: 4).location != NSNotFound { out += "#…" }
            last = match.range.location + match.range.length
        }
        out += text.substring(from: last)
        guard !home.isEmpty else { return out }
        let folder = try! NSRegularExpression(
            pattern: NSRegularExpression.escapedPattern(for: home) + ##"(?=$|[\\/\s"'<>),;:])"##,
            options: .caseInsensitive
        )
        return folder.stringByReplacingMatches(
            in: out, range: NSRange(location: 0, length: (out as NSString).length), withTemplate: "~"
        )
    }

    public func delete() {
        lock.lock()
        defer { lock.unlock() }
        try? FileManager.default.removeItem(at: file)
    }
}
