import Foundation
import Testing
@testable import YoupdatedKit

@Suite struct UpdateTests {
    static let release: AppRelease = {
        let reply: AppReleaseReply = try! Fixtures.reply("app.release/found")
        return reply.release
    }()

    @Test func picksThisPlatformsFile() throws {
        let asset = try #require(AppInstall.asset(in: Self.release, version: "0.12.0"))
        #expect(asset.name == "Youpdated-0.12.0-macOS.dmg")
        #expect(AppInstall.asset(in: Self.release, version: "0.12.1") == nil)
        var plain = Self.release
        plain.assets[0].url = "http://github.com/x.dmg"
        #expect(AppInstall.asset(in: plain, version: "0.12.0") == nil)
    }

    @Test func checksumLineIsLeftOutOfTheNotes() {
        let blocks = ReleaseNotes.blocks(Self.release.notes)
        #expect(!blocks.isEmpty)
        #expect(!blocks.contains { $0.text.contains("SHA-256") })
        #expect(blocks.contains { $0.kind == .heading && $0.text == "New" })
    }

    @Test func hashesAFile() throws {
        let file = FileManager.default.temporaryDirectory.appending(path: "youpdated-sha-\(UUID().uuidString)")
        try Data("abc".utf8).write(to: file)
        defer { try? FileManager.default.removeItem(at: file) }
        #expect(try AppInstall.sha256(of: file) == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")
    }

    @Test func checksTheAppInTheImage() throws {
        let folder = FileManager.default.temporaryDirectory.appending(path: "youpdated-app-\(UUID().uuidString)")
        let app = folder.appending(path: AppInstall.appName)
        try FileManager.default.createDirectory(at: app.appending(path: "Contents"), withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: folder) }
        #expect(AppInstall.problem(with: app, bundleIdentifier: "dev.youpdated", version: "0.12.0") != nil)
        let info: NSDictionary = ["CFBundleIdentifier": "dev.youpdated", "CFBundleShortVersionString": "0.12.0"]
        info.write(to: app.appending(path: "Contents/Info.plist"), atomically: true)
        #expect(AppInstall.problem(with: app, bundleIdentifier: "dev.youpdated", version: "0.12.0") == nil)
        #expect(AppInstall.problem(with: app, bundleIdentifier: "dev.other", version: "0.12.0") != nil)
        #expect(AppInstall.problem(with: app, bundleIdentifier: "dev.youpdated", version: "0.13.0") != nil)
    }

    @Test func replacesOnlyWhereItCanWrite() throws {
        let folder = FileManager.default.temporaryDirectory.appending(path: "youpdated-place-\(UUID().uuidString)")
        let app = folder.appending(path: AppInstall.appName)
        try FileManager.default.createDirectory(at: app, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: folder) }
        #expect(AppInstall.blocker(bundle: app, development: false) == nil)
        #expect(AppInstall.blocker(bundle: app, development: true) == .development)
        let translocated = URL(filePath: "/private/var/folders/x/AppTranslocation/ABC/d/Youpdated.app")
        #expect(AppInstall.blocker(bundle: translocated, development: false) == .translocated)
        try FileManager.default.setAttributes([.posixPermissions: 0o555], ofItemAtPath: folder.path)
        defer { try? FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: folder.path) }
        #expect(AppInstall.blocker(bundle: app, development: false) == .notWritable)
    }

    @Test func findsLeftovers() throws {
        let folder = FileManager.default.temporaryDirectory.appending(path: "youpdated-left-\(UUID().uuidString)")
        let app = folder.appending(path: AppInstall.appName)
        for name in [AppInstall.appName, ".Youpdated-update-0.12.0.app", ".Youpdated-previous.app", "Other.app"] {
            try FileManager.default.createDirectory(at: folder.appending(path: name), withIntermediateDirectories: true)
        }
        defer { try? FileManager.default.removeItem(at: folder) }
        let names = Set(AppInstall.leftovers(beside: app).map(\.lastPathComponent))
        #expect(names == [".Youpdated-update-0.12.0.app", ".Youpdated-previous.app"])
        #expect(AppInstall.stagedURL(beside: app, version: "0.12.0").lastPathComponent == ".Youpdated-update-0.12.0.app")
    }

    @Test func relaunchScriptSwapsTheApp() async throws {
        let folder = FileManager.default.temporaryDirectory.appending(path: "youpdated-swap-\(UUID().uuidString)")
        let app = folder.appending(path: "Youpdated.app")
        let staged = AppInstall.stagedURL(beside: app, version: "0.12.0")
        let work = folder.appending(path: "work")
        for (url, marker) in [(app, "old"), (staged, "new")] {
            try FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
            try Data(marker.utf8).write(to: url.appending(path: "marker"))
        }
        try FileManager.default.createDirectory(at: work, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: folder) }
        let script = AppInstall.relaunchScript.replacingOccurrences(of: "open \"$app\"", with: "true")
        let process = Process()
        process.executableURL = URL(filePath: "/bin/sh")
        process.arguments = ["-c", script, "youpdated-update", "999999", app.path, staged.path, work.path]
        try process.run()
        process.waitUntilExit()
        #expect(process.terminationStatus == 0)
        #expect(try String(contentsOf: app.appending(path: "marker"), encoding: .utf8) == "new")
        #expect(!FileManager.default.fileExists(atPath: staged.path))
        #expect(!FileManager.default.fileExists(atPath: work.path))
        #expect(AppInstall.leftovers(beside: app).isEmpty)
    }

    @Test func proxiesForTheDownload() throws {
        #expect(try AppInstall.connectionProxy(nil) == nil)
        #expect(try AppInstall.connectionProxy("  ") == nil)
        let socks = try #require(try AppInstall.connectionProxy("socks5://127.0.0.1:9050"))
        #expect(socks[kCFNetworkProxiesSOCKSProxy as String] as? String == "127.0.0.1")
        #expect(socks[kCFNetworkProxiesSOCKSPort as String] as? Int == 9050)
        let http = try #require(try AppInstall.connectionProxy("http://proxy.local:3128"))
        #expect(http["HTTPSPort"] as? Int == 3128)
        #expect(throws: AppInstall.ProxyError.self) { try AppInstall.connectionProxy("socks5://me:secret@host:1080") }
        #expect(throws: AppInstall.ProxyError.self) { try AppInstall.connectionProxy("ftp://host") }
    }

    @Test func launchOutcomes() {
        #expect(LaunchHistory.outcome(current: "0.12.0", last: nil, launchedBefore: false, pending: nil) == .nothing)
        #expect(LaunchHistory.outcome(current: "0.12.0", last: nil, launchedBefore: true, pending: nil) == .updated(from: nil))
        #expect(LaunchHistory.outcome(current: "0.12.0", last: "0.11.0", launchedBefore: true, pending: nil) == .updated(from: "0.11.0"))
        #expect(LaunchHistory.outcome(current: "0.12.0", last: "0.12.0", launchedBefore: true, pending: nil) == .nothing)
        #expect(LaunchHistory.outcome(current: "0.12.0", last: "0.11.0", launchedBefore: true, pending: "0.12.0") == .updated(from: "0.11.0"))
        #expect(LaunchHistory.outcome(current: "0.11.0", last: "0.11.0", launchedBefore: true, pending: "0.12.0") == .updateFailed(version: "0.12.0"))
    }

    @Test func contributorsMatchTheSharedList() throws {
        struct Shared: Decodable { let contributors: [Contributors.Person] }
        let url = Fixtures.root
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()  // apps
            .appending(path: "shared/contributors.json")
        let shared = try JSONDecoder().decode(Shared.self, from: Data(contentsOf: url))
        #expect(Contributors.all == shared.contributors)
        #expect(!Contributors.all.isEmpty)
    }

    @Test func itemForTheRunningVersion() {
        let item = InboxItem(
            id: "a", source: "git", target: "github.com/Void1-1/youpdated", display: "Void1-1/youpdated",
            title: "app-macos-v0.12.0", url: "https://github.com/Void1-1/youpdated/releases/tag/app-macos-v0.12.0",
            version: "app-macos-v0.12.0", published: nil, tags: [], body: "Notes", foundAt: Date(), read: true,
            baseline: true, priority: .high, starred: true, snoozedUntil: nil, adds: nil)
        #expect(AppUpdate.item(for: "0.12.0", in: [item])?.id == "a")
        #expect(AppUpdate.item(for: "0.11.0", in: [item]) == nil)
        #expect(AppUpdate.update(from: item)?.notes == "Notes")
    }
}
