import Foundation
import Testing
@testable import YoupdatedKit

/// The configs folder as the engines see it
final class FakeConfigs: @unchecked Sendable {
    struct Config {
        var name: String
        var encrypted = false
        var locked = false
    }

    private let lock = NSLock()
    private var _configs: [Config]
    private var _default: String
    private var _engines: [(name: String, engine: FakeEngine)] = []
    /// Engines started without a config, which use the default
    private var unnamed: Set<ObjectIdentifier> = []
    /// Ops that new engines don't answer until released
    nonisolated(unsafe) var held: [String] = []
    /// What `configs.remove` does to the folder
    nonisolated(unsafe) var removing: (@Sendable () -> Void)?

    init(_ configs: [Config], default name: String) {
        _configs = configs
        _default = name
    }

    static let folder = "/Users/me/Library/Application Support/youpdated"

    static func files(_ name: String) -> EngineFiles {
        EngineFiles(config: "\(folder)/configs/\(name).yaml", history: "\(folder)/history/\(name)-state.sqlite3")
    }

    var defaultName: String {
        get { lock.withLock { _default } }
        set { lock.withLock { _default = newValue }; update() }
    }
    var configs: [Config] {
        get { lock.withLock { _configs } }
        set { lock.withLock { _configs = newValue }; update() }
    }
    var engines: [(name: String, engine: FakeEngine)] { lock.withLock { _engines } }
    func engines(_ name: String) -> [FakeEngine] { engines.filter { $0.name == name }.map(\.engine) }
    func requests(_ op: String) -> [(name: String, request: [String: Any])] {
        engines.flatMap { entry in entry.engine.requests(op).map { (entry.name, $0) } }
    }

    func launch(_ files: EngineFiles?) -> FakeEngine {
        let name = files.map { ConfigName(path: $0.config)!.value } ?? defaultName
        let engine = FakeEngine()
        for op in held { engine.hold(op) }
        engine.received = { [weak self] op in
            if op == "config.init" { self?.configs.append(Config(name: name)) }
            if op == "configs.remove" { self?.removing?() }
        }
        lock.withLock {
            _engines.append((name, engine))
            if files == nil { unnamed.insert(ObjectIdentifier(engine)) }
        }
        update()
        return engine
    }

    private func update() {
        let configs = configs, standard = defaultName
        var rows: [[String: Any]] = configs.map { Self.row($0.name, encrypted: $0.encrypted, isDefault: $0.name == standard) }
        if !configs.contains(where: { $0.name == "default" }) {
            rows.insert(Self.row("default", exists: false, encrypted: false, isDefault: standard == "default"), at: 0)
        }
        let known = standard == "default" || configs.contains { $0.name == standard }
        let list: [String: Any] = [
            "ok": true, "configs": rows, "default": standard, "default_error": known ? NSNull() : "no config named \(standard)" as Any,
        ]
        for (name, engine) in engines {
            engine.answer("configs.list", reply: list)
            if !known, lock.withLock({ unnamed.contains(ObjectIdentifier(engine)) }) {
                engine.answer("status", reply: [
                    "ok": false, "error": ["code": "config_error", "message": "no config named \(standard)"],
                ])
                continue
            }
            let config = configs.first { $0.name == name }
            let encrypted = config?.encrypted == true
            engine.answer("status", reply: statusReply([
                "config_path": Self.files(name).config, "history_path": Self.files(name).history,
                "config_exists": config != nil, "encrypted": ["config": encrypted, "history": encrypted],
                "locked": config?.locked == true,
            ]))
        }
    }

    private static func row(_ name: String, exists: Bool = true, encrypted: Bool, isDefault: Bool) -> [String: Any] {
        ["name": name, "exists": exists, "encrypted": encrypted, "default": isDefault, "error": NSNull(),
         "config_path": files(name).config, "history_path": files(name).history]
    }
}

@MainActor
struct ConfigsHarness {
    let folder: FakeConfigs
    let platform = FakePlatform()
    let scratch = ScratchDefaults()
    let defaults: AppDefaults
    let configs: ConfigsModel

    init(_ list: [FakeConfigs.Config], default name: String = "default", on: Bool = true, setUp: (AppDefaults) -> Void = { _ in }) {
        let folder = FakeConfigs(list, default: name)
        let platform = platform
        let clock = TestClock()
        let defaults = AppDefaults(scratch.defaults)
        defaults.usesMultipleConfigs = on
        setUp(defaults)
        let preferences = AppPreferences(defaults)
        self.folder = folder
        self.defaults = defaults
        configs = ConfigsModel(
            make: { target, name in
                AppModel(
                    launch: { folder.launch(target.files) }, platform: platform, defaults: defaults.copy(),
                    preferences: preferences, target: target, configName: name, appVersion: "1.0.0",
                    now: { clock.now }, sleep: { _ in await Task.yield() })
            },
            helper: { folder.launch($0) }, defaults: defaults, appVersion: "1.0.0")
    }

    func model(_ name: String) -> AppModel { configs.model(named: ConfigName(name)!)! }

    func settle(_ done: () -> Bool) async {
        for _ in 0..<500 where !done() { try? await Task.sleep(for: .milliseconds(5)) }
    }

    func launch() async {
        await configs.launch()
        await settle { configs.models.allSatisfy { !$0.isRunning || $0.inbox.loaded || $0.isLocked } }
    }
}

nonisolated(unsafe) private let standardTargets: [[String: Any]] = [[
    "source": "git", "key": "github.com/Void1-1/youpdated", "display": "Void1-1/youpdated", "priority": "normal",
    "starred": true, "last_checked": NSNull(), "last_error": NSNull(), "unread": 0,
]]

@MainActor
@Suite struct ConfigsModelTests {
    typealias Config = FakeConfigs.Config
    static let three = [Config(name: "default"), Config(name: "games"), Config(name: "work", encrypted: true, locked: true)]

    @Test func offShowsOnlyTheDefault() async {
        let harness = ConfigsHarness(Self.three, default: "games", on: false)
        await harness.launch()
        #expect(harness.configs.models.map(\.configName.value) == ["games"])
        #expect(harness.configs.isAvailable && !harness.configs.isOn)
        #expect(harness.folder.engines.map(\.name) == ["games"])
        // as before multiple configs: closing the window changes nothing
        await harness.configs.tabClosed(harness.configs.primary)
        #expect(harness.configs.primary.isRunning)
    }

    @Test func offFollowsANewDefault() async {
        let harness = ConfigsHarness(Self.three, on: false)
        await harness.launch()
        let window = harness.configs.primary.id
        harness.folder.defaultName = "games"
        await harness.configs.refresh()
        #expect(harness.configs.primary.configName.value == "games")
        #expect(harness.configs.primary.id == window)
        #expect(harness.folder.engines.map(\.name) == ["default", "games"])
        await harness.configs.refresh()
        #expect(harness.folder.engines.count == 2)
    }

    @Test func offSaysWhenTheDefaultIsMissing() async {
        let harness = ConfigsHarness(Self.three, on: false)
        await harness.launch()
        harness.folder.defaultName = "gone"
        await harness.configs.refresh()
        #expect(harness.configs.defaultError == "no config named gone")
    }

    @Test func defaultsForLaunchAndClosedTabs() async {
        let harness = ConfigsHarness(Self.three)
        await harness.launch()
        let configs = harness.configs
        #expect(configs.models.map(\.configName.value) == ["default", "games", "work"])
        #expect(configs.models.filter(configs.opensAtLaunch).map(\.configName.value) == ["default"])
        #expect(configs.models.filter(configs.checksWhenClosed).map(\.configName.value) == ["default", "games"])
        #expect(configs.models.filter(configs.hasTab).map(\.configName.value) == ["default"])
        #expect(harness.model("games").isRunning && !harness.model("work").isRunning)
        #expect(configs.isLocked(harness.model("work")))
        #expect(configs.addable.map(\.configName.value) == ["default", "games"])
    }

    @Test func openAtLaunchFollowsTheOptions() async {
        let harness = ConfigsHarness(Self.three, default: "default") {
            $0.setOpensAtLaunch(false, for: .default)
            $0.setChecksWhenClosed(false, for: .default)
            $0.setOpensAtLaunch(true, for: ConfigName("games")!)
        }
        var opened: [String]?
        harness.configs.started = { [configs = harness.configs] in
            opened = configs.models.filter(configs.hasTab).map(\.configName.value)
        }
        await harness.launch()
        #expect(opened == ["games"])
        #expect(!harness.model("default").isRunning && harness.model("games").isRunning)
    }

    @Test func closingAnEncryptedTabLocksIt() async {
        let harness = ConfigsHarness([Config(name: "default"), Config(name: "work", encrypted: true)])
        await harness.launch()
        let work = harness.model("work")
        harness.configs.open(work)
        await harness.settle { work.inbox.loaded }
        #expect(!harness.configs.isLocked(work))
        await harness.configs.tabClosed(work)
        #expect(!work.isRunning && harness.configs.isLocked(work) && work.inbox.items.isEmpty && work.unread == 0)
        harness.platform.keys[work.configName] = AppModelTests.key
        harness.folder.configs = [Config(name: "default"), Config(name: "work", encrypted: true, locked: true)]
        harness.configs.open(work)
        await harness.settle { work.needsPassphrase }
        #expect(work.needsPassphrase && work.canUnlockWithStoredKey)
    }

    @Test func closingAPlainTabKeepsChecking() async {
        let harness = ConfigsHarness(Self.three)
        await harness.launch()
        let games = harness.model("games")
        harness.configs.open(games)
        await harness.configs.tabClosed(games)
        #expect(games.isRunning && !harness.configs.hasTab(games))
        await harness.configs.setChecksWhenClosed(false, games)
        #expect(!games.isRunning)
        await harness.configs.setChecksWhenClosed(true, games)
        await harness.settle { games.inbox.loaded }
        #expect(games.isRunning)
    }

    @Test func lockedConfigsAddNothingToTheCount() async {
        let harness = ConfigsHarness(Self.three)
        await harness.launch()
        #expect(harness.configs.unread == harness.model("default").unread + harness.model("games").unread)
        #expect(harness.configs.unread > 0)
    }

    @Test func renameMovesWhatTheAppKeeps() async throws {
        let harness = ConfigsHarness(Self.three)
        await harness.launch()
        let configs = harness.configs, games = harness.model("games"), id = games.id
        let office = ConfigName("office")!
        configs.setOpensAtLaunch(true, games)
        harness.platform.keys[games.configName] = "key"
        harness.folder.configs[1].name = "office"
        try await configs.rename(games, to: "Office")
        #expect(games.configName == office && games.id == id)
        #expect(harness.defaults.opensAtLaunch(office) == true)
        #expect(harness.defaults.opensAtLaunch(ConfigName("games")!) == nil)
        #expect(harness.platform.keys == [office: "key"])
        #expect(games.target.files == FakeConfigs.files("office"))
        await harness.settle { games.inbox.loaded }
        #expect(games.isRunning && configs.models.count == 3)
        let sent = harness.folder.requests("configs.rename")
        #expect(sent.count == 1 && sent[0].name == "default")
        #expect(sent[0].request["from"] as? String == "games" && sent[0].request["to"] as? String == "office")
        #expect(harness.folder.engines("games").allSatisfy { $0.ops.last == "shutdown" })
    }

    @Test func renameNeedsAFreeName() async {
        let harness = ConfigsHarness(Self.three)
        await harness.launch()
        for typed in ["work", "Default", "my games", ""] {
            await #expect(throws: ConfigsModel.ChangeError.self) {
                try await harness.configs.rename(harness.model("games"), to: typed)
            }
        }
        #expect(harness.model("games").isRunning)
        #expect(harness.folder.requests("configs.rename").isEmpty)
    }

    @Test func renameWithNoOtherEngineStartsOne() async throws {
        let harness = ConfigsHarness([Config(name: "work")], default: "work")
        await harness.launch()
        let work = harness.model("work")
        harness.folder.configs = [Config(name: "office")]
        harness.folder.defaultName = "office"
        try await harness.configs.rename(work, to: "office")
        #expect(harness.folder.requests("configs.rename").map(\.name) == ["default"])
        await harness.settle { work.inbox.loaded }
        #expect(harness.configs.primary === work && work.configName.value == "office")
    }

    @Test func aFailedRenameChangesNothing() async {
        let harness = ConfigsHarness(Self.three)
        await harness.launch()
        harness.folder.engines("default")[0].answer("configs.rename", with: "configs.rename/history_busy")
        let games = harness.model("games")
        await #expect(throws: EngineError.self) { try await harness.configs.rename(games, to: "office") }
        await harness.settle { games.inbox.loaded }
        #expect(games.configName.value == "games" && games.isRunning)
    }

    @Test func removingForgetsIt() async throws {
        let harness = ConfigsHarness(Self.three)
        await harness.launch()
        let games = harness.model("games")
        harness.configs.open(games)
        harness.configs.setOpensAtLaunch(true, games)
        harness.platform.keys[games.configName] = "key"
        var closed: [String] = []
        harness.configs.closeWindow = { closed.append($0.configName.value) }
        harness.folder.configs.remove(at: 1)
        try await harness.configs.remove(games)
        #expect(closed == ["games"] && !games.isRunning)
        #expect(harness.configs.models.map(\.configName.value) == ["default", "work"])
        #expect(harness.platform.keys.isEmpty && harness.defaults.opensAtLaunch(ConfigName("games")!) == nil)
    }

    @Test func removingTheDefaultWithNoOtherEngineRunningLeavesItRemoved() async throws {
        let harness = ConfigsHarness(
            [Config(name: "default", encrypted: true, locked: true), Config(name: "work")], default: "work")
        await harness.launch()
        let folder = harness.folder
        folder.removing = {
            folder.configs.removeAll { $0.name == "work" }
            folder.defaultName = "default"
        }
        try await harness.configs.remove(harness.model("work"))
        await harness.settle { harness.configs.primary.isLocked }
        #expect(harness.configs.models.map(\.configName.value) == ["default"])
        #expect(harness.configs.primary.configName == .default && harness.configs.hasTab(harness.configs.primary))
        #expect(folder.requests("config.init").isEmpty && folder.engines("work").count == 1)
    }

    @Test func aMissingDefaultStillOpensTheOthers() async {
        let harness = ConfigsHarness(Self.three, default: "gone")
        await harness.launch()
        let configs = harness.configs
        await harness.settle { configs.primary.inbox.loaded && harness.model("games").inbox.loaded }
        #expect(configs.primary.configName == .default && configs.hasTab(configs.primary))
        #expect(configs.primary.inbox.loaded && harness.model("games").inbox.loaded)
        #expect(configs.defaultError == "no config named gone")
        #expect(harness.folder.requests("config.init").isEmpty)
        let engines = harness.folder.engines.count
        await configs.refresh()
        #expect(harness.folder.engines.count == engines)
    }

    @Test func resumingClearsAClosedConfigsPause() async {
        let harness = ConfigsHarness(Self.three)
        await harness.launch()
        #expect(!harness.model("work").isRunning)
        harness.configs.pause(.untilResumed)
        await harness.configs.resume()
        #expect(harness.configs.models.allSatisfy { $0.pause == .none })
        #expect(!harness.model("work").isRunning)
    }

    @Test func aConfigRemovedInTheTerminalCloses() async {
        let harness = ConfigsHarness(Self.three)
        await harness.launch()
        let games = harness.model("games")
        harness.folder.configs = [Config(name: "default"), Config(name: "new")]
        await harness.configs.refresh()
        #expect(harness.configs.models.map(\.configName.value) == ["default", "new"])
        #expect(!games.isRunning && harness.folder.requests("config.init").isEmpty)
    }

    @Test func createMakesAConfigInATab() async throws {
        let harness = ConfigsHarness([Config(name: "default")])
        await harness.launch()
        await #expect(throws: ConfigsModel.ChangeError.self) { try await harness.configs.create("default") }
        let created = try await harness.configs.create("Games")
        let sent = harness.folder.requests("config.init")
        #expect(sent.map(\.name) == ["games"] && sent.first?.request["self_watch"] as? Bool == false)
        #expect(harness.configs.hasTab(created) && created.configName.value == "games" && !created.isDefault)
        #expect(harness.configs.models.count == 2)
    }

    @Test func createEncryptsAndRemembers() async throws {
        let harness = ConfigsHarness([Config(name: "default")])
        await harness.launch()
        let created = try await harness.configs.create("secret", passphrase: "pass", remember: true)
        #expect(harness.folder.engines("secret")[0].ops.contains("encryption.enable"))
        #expect(harness.platform.keys[created.configName] != nil && harness.platform.keys[.default] == nil)
    }

    @Test func mergeStopsTheSourcesAndKeepsTheirKeys() async throws {
        let harness = ConfigsHarness([Config(name: "default"), Config(name: "games"), Config(name: "work", encrypted: true, locked: true)])
        await harness.launch()
        let configs = harness.configs
        #expect(configs.mergeSource(harness.model("work")) == nil)
        let sources = try [harness.model("games"), harness.model("work")].map {
            try #require(configs.mergeSource($0, passphrase: $0.configName.value == "work" ? "secret" : ""))
        }
        _ = try await configs.previewMerge(sources, into: configs.primary)
        harness.folder.engines("default")[0].script("configs.merge", "configs.merge/plaintext_unconfirmed")
        await #expect(throws: EngineError.self) { try await configs.merge(sources, into: configs.primary, delete: false, allowPlaintext: false) }
        try await configs.merge(sources, into: configs.primary, delete: false, allowPlaintext: true)
        let sent = harness.folder.requests("configs.merge")
        #expect(sent.map { $0.request["test"] as? Bool } == [true, false, false])
        #expect(sent.map { $0.request["allow_plaintext"] as? Bool } == [false, false, true])
        let from = sent.last?.request["from"] as? [[String: Any]]
        #expect(from?[0]["passphrase"] == nil && from?[1]["passphrase"] as? String == "secret")
        await harness.settle { harness.model("games").inbox.loaded }
        #expect(harness.model("games").isRunning)
    }

    @Test func mergeNeedsTheDefaultUnlocked() async {
        let harness = ConfigsHarness([Config(name: "default", encrypted: true, locked: true), Config(name: "games")])
        await harness.launch()
        #expect(!harness.configs.canMerge(into: harness.configs.primary))
        await #expect(throws: ConfigsModel.ChangeError.self) {
            try await harness.configs.merge(
                [MergeSource(name: ConfigName("games")!)], into: harness.configs.primary, delete: false, allowPlaintext: false)
        }
    }

    @Test func turningItOffKeepsOnlyTheDefault() async {
        let harness = ConfigsHarness(Self.three)
        await harness.launch()
        let configs = harness.configs, games = harness.model("games")
        configs.open(games)
        #expect(configs.otherTabs.map(\.configName.value) == ["games"])
        var closed: [String] = []
        configs.closeWindow = { closed.append($0.configName.value) }
        await configs.turnOff()
        #expect(!configs.isOn && !harness.defaults.usesMultipleConfigs)
        #expect(configs.models.map(\.configName.value) == ["default"] && configs.primary.isRunning)
        #expect(!games.isRunning && closed.contains("games"))
        #expect(configs.primary.target.files == nil)
        await configs.turnOn()
        #expect(configs.models.count == 3 && configs.otherTabs.isEmpty)
    }

    @Test func mergingIntoAnotherConfigUsesItsEngine() async throws {
        let harness = ConfigsHarness(Self.three)
        await harness.launch()
        let source = try #require(harness.configs.mergeSource(harness.model("default")))
        _ = try await harness.configs.previewMerge([source], into: harness.model("games"))
        #expect(harness.folder.requests("configs.merge").map(\.name) == ["games"])
    }

    @Test func theOrderIsKeptAndFollowsARename() async throws {
        let harness = ConfigsHarness(Self.three)
        await harness.launch()
        let configs = harness.configs
        configs.move(harness.model("work"), toPlaceOf: harness.model("default"))
        #expect(configs.models.map(\.configName.value) == ["work", "default", "games"])
        #expect(configs.shortcut(harness.model("work")) == 1 && configs.shortcut(harness.model("games")) == 3)
        configs.move(harness.model("work"), toPlaceOf: harness.model("games"))
        #expect(configs.models.map(\.configName.value) == ["default", "games", "work"])
        configs.move(harness.model("games"), toPlaceOf: harness.model("default"))
        harness.folder.configs.append(Config(name: "arcade"))
        await configs.refresh()
        #expect(configs.models.map(\.configName.value) == ["games", "default", "work", "arcade"])
        harness.folder.configs[1].name = "zoo"
        try await configs.rename(harness.model("games"), to: "zoo")
        #expect(configs.models.map(\.configName.value) == ["zoo", "default", "work", "arcade"])
        #expect(configs.primary.configName == .default)
    }

    @Test func theCombinedViewRunsOnlyPlainConfigs() async {
        let harness = ConfigsHarness(Self.three) { $0.setChecksWhenClosed(false, for: ConfigName("games")!) }
        await harness.launch()
        let games = harness.model("games"), work = harness.model("work")
        #expect(!games.isRunning)
        await harness.configs.setCombines(true)
        await harness.settle { games.inbox.loaded }
        #expect(harness.configs.addable.map(\.configName.value) == ["default", "games"])
        #expect(!work.isRunning && harness.configs.locked.map(\.configName.value) == ["work"])
        await harness.configs.setCombines(false)
        #expect(!games.isRunning && harness.model("default").isRunning)
    }

    @Test func wakingAConfigToUnlockItLeavesNothingBehind() async {
        let harness = ConfigsHarness(Self.three)
        await harness.launch()
        let work = harness.model("work")
        await harness.configs.wake(work)
        #expect(work.needsPassphrase && !harness.configs.hasTab(work))
        await harness.configs.rest(work)
        #expect(!work.isRunning)
    }

    @Test func combinedFeedHasEveryConfigsCards() async throws {
        let harness = ConfigsHarness(Self.three)
        await harness.launch()
        let one = harness.model("default"), two = harness.model("games")
        await harness.settle { one.sources.loaded && two.sources.loaded }
        let alone = CombinedFeed([one]), both = CombinedFeed([one, two])
        #expect(alone.heading == one.feed.layout.heading && alone.entries.map(\.card) == one.feed.layout.cards)
        #expect(both.entries.count == alone.entries.count * 2)
        #expect(Set(both.entries.map(\.id)).count == both.entries.count)
        #expect(both.sections.map(\.kind) == alone.sections.map(\.kind))
        #expect(both.heading.title == Wording.newUpdates(one.unread + two.unread))
        var seen: [String] = []
        for _ in both.entries { seen.append(try #require(CombinedFeed([one, two]).move(by: 1)).id) }
        #expect(seen == both.entries.map(\.id))
        #expect([one, two].filter(\.feed.showsSelection).count == 1)
        // A target from Following shows only its config's
        let target = try #require(two.sources.targets.first)
        two.feed.showOnly(target.ref)
        #expect(CombinedFeed([one, two]).entries.allSatisfy { $0.model === two })
        let following = CombinedFollowing([one, two])
        #expect(following.entries.count == one.sources.targets.count + two.sources.targets.count)
        #expect(Set(following.entries.map(\.id)).count == following.entries.count)
    }

    @Test func theCombinedFeedGroupsByConfig() async {
        let harness = ConfigsHarness(Self.three)
        await harness.launch()
        let one = harness.model("default"), two = harness.model("games")
        one.viewOptions.grouping = .day
        let feed = CombinedFeed([one, two], byConfig: true)
        #expect(feed.sections.map(\.title) == ["Default", "Games"])
        #expect(feed.sections.allSatisfy { section in section.entries.allSatisfy { $0.model === section.config } })
        #expect(feed.heading == CombinedFeed([one, two]).heading)
        #expect(CombinedFeed([two], byConfig: true).sections.map(\.title) == ["Games"])
        one.viewOptions.groupsReadUpdates = false
        let apart = CombinedFeed([one, two], byConfig: true).sections
        #expect(apart.filter { $0.config == nil }.allSatisfy { $0.kind == .earlier })
        #expect(Set(apart.map(\.id)).count == apart.count)
    }

    @Test func theCombinedViewCanBeHidden() async {
        let harness = ConfigsHarness(Self.three)
        await harness.launch()
        #expect(harness.configs.canCombine)
        harness.configs.primary.preferences.showsCombined = false
        #expect(!harness.configs.canCombine && harness.configs.hasSeveral)
        #expect(!harness.defaults.showsCombined)
    }

    @Test func contributorPicturesAreOneSettingForAll() async {
        let harness = ConfigsHarness(Self.three)
        await harness.launch()
        #expect(!harness.configs.fetchesContributorPictures)
        await harness.configs.setFetchesContributorPictures(true)
        let changed = harness.folder.requests("settings.set").filter { ($0.request["settings"] as? [String: Bool]) == ["contributor_icons": true] }
        // Not the locked one
        #expect(Set(changed.map(\.name)) == ["default", "games"])
    }

    @Test func watchingYoupdatedIsOfferedInTheDefaultWhileNoneDoes() async {
        let harness = ConfigsHarness([Config(name: "default"), Config(name: "games")], default: "games")
        await harness.launch()
        let configs = harness.configs, other = harness.model("default"), standard = harness.model("games")
        func answer(_ name: String, watches: Bool) async {
            let engine = harness.folder.engines(name).last
            engine?.answer("status", reply: statusReply([
                "config_path": FakeConfigs.files(name).config, "self_watch": watches ? "watching" : "absent",
            ]))
            engine?.answer("targets.list", reply: ["ok": true, "targets": watches ? standardTargets : []])
            await harness.model(name).reload()
        }
        await answer("games", watches: false)
        #expect(other.watchesSelf == true && configs.selfWatchOffer == nil && standard.offersSelfWatch)
        await answer("default", watches: false)
        #expect(configs.selfWatchOffer === standard && !other.offersSelfWatch)
        await answer("games", watches: true)
        #expect(configs.selfWatchOffer == nil)
    }

    @Test func aNewDefaultMovesTheStar() async throws {
        let harness = ConfigsHarness(Self.three)
        await harness.launch()
        harness.folder.defaultName = "games"
        try await harness.configs.makeDefault(ConfigName("games")!)
        #expect(harness.configs.primary === harness.model("games"))
        #expect(harness.model("games").isDefault && !harness.model("default").isDefault)
        #expect(harness.folder.requests("configs.set_default").first?.request["name"] as? String == "games")
        #expect(harness.folder.engines("default").count == 1 && harness.folder.engines("games").count == 1)
    }

    @Test func notificationsSayWhichConfig() async {
        let harness = ConfigsHarness(Self.three)
        await harness.launch()
        harness.platform.posted = []
        await harness.model("games").checkNow()
        #expect(!harness.platform.posted.isEmpty)
        #expect(harness.platform.posted.allSatisfy { $0.config.value == "games" && $0.identifier.hasPrefix("games/") })
        harness.platform.posted = []
        await harness.model("default").checkNow()
        #expect(harness.platform.posted.allSatisfy { $0.config == .default && !$0.identifier.contains("/") || $0.isAppUpdate })
    }

    @Test func settingsAreForTheWholeApp() async {
        let harness = ConfigsHarness(Self.three)
        await harness.launch()
        harness.model("games").viewOptions.density = .compact
        harness.model("games").autoLock.idleMinutes = 15
        #expect(harness.model("default").viewOptions.density == .compact)
        #expect(harness.model("default").autoLock.idleMinutes == 15)
        harness.configs.pause(.untilResumed)
        #expect(harness.model("default").pause == .indefinitely && harness.model("games").pause == .indefinitely)
    }

    @Test func digestTimesArePerConfig() {
        let scratch = ScratchDefaults()
        let defaults = AppDefaults(scratch.defaults), other = defaults.copy()
        other.config = ConfigName("work")!
        defaults.lastDigest = Date(timeIntervalSince1970: 1)
        #expect(other.lastDigest == nil)
        other.lastDigest = Date(timeIntervalSince1970: 2)
        defaults.move(from: other.config, to: ConfigName("office")!)
        #expect(other.lastDigest == nil && defaults.lastDigest == Date(timeIntervalSince1970: 1))
        other.config = ConfigName("office")!
        #expect(other.lastDigest == Date(timeIntervalSince1970: 2))
    }

    @Test func anOlderEngineHasOneConfig() async {
        let harness = ConfigsHarness([Config(name: "default")], on: false)
        await harness.launch()
        #expect(harness.configs.isAvailable)
        let model = ConfigsModel(
            make: { target, name in harness.configs.primary }, helper: { _ in FakeEngine() }, defaults: harness.defaults,
            allowed: false, appVersion: "1.0.0")
        #expect(!model.isAvailable && !model.isOn)
    }

    @Test func engineCommandTakesAConfig() {
        let files = EngineFiles(config: "/a/configs/work.yaml", history: "/a/history/work-state.sqlite3")
        let command = EngineCommand.resolve(files: files, bundle: .main, environment: [:])
        #expect(command.arguments.suffix(4) == ["--config", files.config, "--state", files.history])
        let environment = ["YOUPDATED_ENGINE_CONFIG": "/tmp/y/config.yaml"]
        #expect(EngineCommand.resolve(files: files, bundle: .main, environment: environment).arguments.suffix(2) == ["--config", "/tmp/y/config.yaml"])
        #expect(!EngineCommand.allowsMultipleConfigs(bundle: .main, environment: environment))
        #expect(EngineCommand.allowsMultipleConfigs(bundle: .main, environment: [:]))
    }

    @Test func aReplacedDefaultGetsOneEngine() async {
        let harness = ConfigsHarness([Config(name: "work")], default: "work")
        await harness.launch()
        harness.folder.configs = [Config(name: "office")]
        harness.folder.defaultName = "office"
        await harness.configs.refresh()
        let office = harness.model("office")
        await harness.settle { office.inbox.loaded }
        try? await Task.sleep(for: .milliseconds(50))
        #expect(harness.configs.primary === office && harness.configs.hasTab(office))
        #expect(harness.folder.engines("office").count == 1)
        #expect(harness.folder.engines("work").allSatisfy { $0.ended })
    }

    @Test func openingBeforeLaunchStartsOneEngineAndStillReadsTheList() async {
        let harness = ConfigsHarness(Self.three)
        harness.configs.open(harness.configs.primary)
        await harness.launch()
        #expect(harness.folder.engines("default").count == 1)
        #expect(harness.configs.models.count == 3)
    }

    @Test func closingATabWhileItsEngineStartsEndsTheEngine() async {
        let harness = ConfigsHarness(Self.three)
        await harness.launch()
        let work = harness.model("work")
        harness.folder.held = ["hello"]
        harness.configs.open(work)
        await harness.settle { harness.folder.engines("work").first?.ops == ["hello"] }
        await harness.configs.tabClosed(work)
        #expect(!work.isRunning && harness.folder.engines("work").map(\.ended) == [true])

        harness.folder.held = []
        harness.configs.open(work)
        await harness.settle { work.needsPassphrase }
        #expect(work.engineState == .ready && work.engine != nil)
        #expect(harness.folder.engines("work").map(\.ended) == [true, false])
    }

    @Test func closingATabRightAwayStartsNoEngine() async {
        let harness = ConfigsHarness(Self.three)
        await harness.launch()
        let work = harness.model("work")
        harness.configs.open(work)
        await harness.configs.tabClosed(work)
        try? await Task.sleep(for: .milliseconds(50))
        #expect(!work.isRunning && work.engine == nil)
        #expect(harness.folder.engines("work").allSatisfy { $0.ended })
    }

    static func closedGames() -> ConfigsHarness {
        ConfigsHarness(three) { $0.setChecksWhenClosed(false, for: ConfigName("games")!) }
    }

    @Test(arguments: [AppModel.NotificationAction.open, .markRead, .snooze])
    func aNotificationsButtonsWorkWhileItsConfigIsClosed(action: AppModel.NotificationAction) async {
        let harness = Self.closedGames()
        await harness.launch()
        let games = harness.model("games"), link = URL(string: "https://example.com/1")!
        #expect(!games.isRunning)
        let until = await harness.configs.respond(action, itemIds: ["i_1"], url: link, config: games.configName)
        let engine = harness.folder.engines("games").first
        #expect(harness.platform.opened == (action == .open ? [link] : []))
        #expect((until != nil) == (action == .snooze))
        #expect(engine?.requests(action == .snooze ? "inbox.snooze" : "inbox.mark").count == 1)
        #expect(!games.isRunning && engine?.ended == true)
    }

    @Test func aLockedConfigsNotificationIsRemindedOfOrShown() async {
        let harness = ConfigsHarness(Self.three)
        await harness.launch()
        let work = harness.model("work")
        var shown: [String] = []
        harness.configs.showConfig = { shown.append($0.configName.value) }
        let until = await harness.configs.respond(.snooze, itemIds: ["i_1"], url: nil, config: work.configName)
        #expect(until == work.currentDate.addingTimeInterval(3600) && shown.isEmpty)
        #expect(await harness.configs.respond(.markRead, itemIds: ["i_1"], url: nil, config: work.configName) == nil)
        #expect(shown == ["work"] && !work.isRunning)
    }

    @Test func aClosedConfigIsAwakeOnlyForWhatNeedsIt() async throws {
        let harness = Self.closedGames()
        await harness.launch()
        let games = harness.model("games"), work = harness.model("work")
        let loaded = try await harness.configs.awake(games) { $0.isRunning && $0.inbox.loaded }
        #expect(loaded && !games.isRunning)
        await #expect(throws: ConfigsModel.WakeError.locked) { try await harness.configs.awake(work) { _ in } }
        #expect(!work.isRunning)
    }
}
