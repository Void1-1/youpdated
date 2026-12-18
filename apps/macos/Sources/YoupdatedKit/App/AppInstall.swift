import CryptoKit
import Foundation

public enum AppInstall {
    public enum Blocker: Equatable, Sendable {
        /// scripts/make-dev-app.sh's build
        case development
        /// Gatekeeper runs a downloaded app from a random read-only folder until it's moved
        case translocated
        /// Run from the .dmg, or another read-only volume
        case readOnlyVolume
        /// The folder it's in, or the app, can't be written by this user
        case notWritable
        case noChecksum
    }

    public static let appName = "Youpdated.app"
    static let stagedPrefix = ".Youpdated-update-"
    static let previousName = ".Youpdated-previous.app"

    public static func blocker(bundle: URL, development: Bool, fileManager: FileManager = .default) -> Blocker? {
        if development { return .development }
        if bundle.path.contains("/AppTranslocation/") { return .translocated }
        if (try? bundle.resourceValues(forKeys: [.volumeIsReadOnlyKey]))?.volumeIsReadOnly == true {
            return .readOnlyVolume
        }
        let parent = bundle.deletingLastPathComponent()
        guard fileManager.isWritableFile(atPath: parent.path), fileManager.isWritableFile(atPath: bundle.path) else {
            return .notWritable
        }
        return nil
    }

    /// This platform's file in ``release``, for ``version``
    public static func asset(in release: AppRelease, version: String) -> AppRelease.Asset? {
        let name = AppUpdate.assetName(version: version)
        return release.assets.first { $0.name == name && $0.url.hasPrefix("https://") }
    }

    public static func sha256(of url: URL) throws -> String {
        let handle = try FileHandle(forReadingFrom: url)
        defer { try? handle.close() }
        var hasher = SHA256()
        while let chunk = try handle.read(upToCount: 1 << 20), !chunk.isEmpty {
            hasher.update(data: chunk)
        }
        return hasher.finalize().map { String(format: "%02x", $0) }.joined()
    }

    public static func problem(with candidate: URL, bundleIdentifier: String, version: String) -> String? {
        let plist = candidate.appending(path: "Contents/Info.plist")
        guard let info = NSDictionary(contentsOf: plist) as? [String: Any] else {
            return String(localized: "The download has no Youpdated app in it.")
        }
        guard info["CFBundleIdentifier"] as? String == bundleIdentifier else {
            return String(localized: "The app in the download isn't Youpdated.")
        }
        let found = info["CFBundleShortVersionString"] as? String ?? ""
        guard found == version else {
            return String(localized: "The download is Youpdated \(found), not \(version).")
        }
        return nil
    }

    /// The new copy's place beside ``bundle``
    public static func stagedURL(beside bundle: URL, version: String) -> URL {
        bundle.deletingLastPathComponent().appending(path: "\(stagedPrefix)\(version).app")
    }

    /// Copies a failed or interrupted update left beside ``bundle``
    public static func leftovers(beside bundle: URL, fileManager: FileManager = .default) -> [URL] {
        let parent = bundle.deletingLastPathComponent()
        let names = (try? fileManager.contentsOfDirectory(atPath: parent.path)) ?? []
        return names
            .filter { ($0.hasPrefix(stagedPrefix) && $0.hasSuffix(".app")) || $0 == previousName }
            .map { parent.appending(path: $0) }
    }

    /// Run with `/bin/sh -c <script> youpdated-update <pid> <app> <staged> <work>`
    public static let relaunchScript = """
        pid=$1 app=$2 staged=$3 work=$4
        previous="$(dirname "$app")/\(previousName)"
        tries=0
        while kill -0 "$pid" 2>/dev/null; do
          tries=$((tries + 1))
          [ "$tries" -gt 600 ] && exit 1
          sleep 0.1
        done
        rm -rf "$previous"
        if mv "$app" "$previous"; then
          if mv "$staged" "$app"; then
            rm -rf "$previous"
          else
            mv "$previous" "$app"
          fi
        fi
        rm -rf "$staged" "$work"
        open "$app"
        """

    /// A proxy for `URLSessionConfiguration.connectionProxyDictionary`, from `settings.privacy.proxy`
    public static func connectionProxy(_ proxy: String?) throws -> [AnyHashable: Any]? {
        guard let proxy = proxy?.trimmingCharacters(in: .whitespaces), !proxy.isEmpty else { return nil }
        guard let url = URLComponents(string: proxy), let scheme = url.scheme?.lowercased(), let host = url.host,
              !host.isEmpty
        else { throw ProxyError(proxy: proxy) }
        guard url.user == nil, url.password == nil else { throw ProxyError(proxy: proxy) }
        switch scheme {
        case "socks5", "socks5h", "socks":
            return [
                kCFNetworkProxiesSOCKSEnable as String: true,
                kCFNetworkProxiesSOCKSProxy as String: host,
                kCFNetworkProxiesSOCKSPort as String: url.port ?? 1080,
            ]
        case "http", "https":
            let port = url.port ?? (scheme == "https" ? 443 : 80)
            return [
                "HTTPEnable": true, "HTTPProxy": host, "HTTPPort": port,
                "HTTPSEnable": true, "HTTPSProxy": host, "HTTPSPort": port,
            ]
        default:
            throw ProxyError(proxy: proxy)
        }
    }

    public struct ProxyError: LocalizedError, Equatable {
        public var proxy: String

        public var errorDescription: String? {
            String(localized: "Updates can't be downloaded through the proxy in Settings → Privacy.")
        }
    }
}

public enum LaunchHistory {
    public enum Outcome: Equatable, Sendable {
        case nothing
        case updated(from: String?)
        case updateFailed(version: String)
    }

    public static func outcome(current: String, last: String?, launchedBefore: Bool, pending: String?) -> Outcome {
        if let pending, AppUpdate.compare(pending, current) == .orderedDescending {
            return .updateFailed(version: pending)
        }
        guard let last else { return launchedBefore ? .updated(from: nil) : .nothing }
        return AppUpdate.compare(current, last) == .orderedDescending ? .updated(from: last) : .nothing
    }
}
