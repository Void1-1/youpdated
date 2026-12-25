import Foundation
import Observation

/// Every named config: which are open in a tab, which only check in the background, and which is the default
@MainActor
@Observable
public final class ConfigsModel {
    /// A model with its own engine on `target`, once launched
    public typealias Make = @MainActor (EngineTarget, ConfigName) -> AppModel

    /// Settings → Advanced
    public private(set) var isOn: Bool
    public private(set) var models: [AppModel]
    public private(set) var primary: AppModel
    public private(set) var tabs: [AppModel.ID] = []
    /// The config whose tab was used last
    private var activeID: AppModel.ID?
    /// From `configs.list`
    public private(set) var configs: [ConfigInfo] = []
    public private(set) var defaultError: String?
    private var defaultName: ConfigName = .default
    private var optionChanges = 0
    private var combines = false

    @ObservationIgnored public var closeWindow: ((AppModel) -> Void)?
    /// Opens its tab, to unlock it
    @ObservationIgnored public var showConfig: ((AppModel) -> Void)?
    @ObservationIgnored public var started: (() -> Void)?
    @ObservationIgnored private let make: Make
    @ObservationIgnored private let helper: @Sendable (EngineFiles) throws -> EngineTransport
    @ObservationIgnored private let defaults: AppDefaults
    @ObservationIgnored private let allowed: Bool
    @ObservationIgnored private let client: ClientInfo
    @ObservationIgnored private var named: EngineFiles?
    /// A rename or merge has engines stopped on purpose
    @ObservationIgnored private var changing = false {
        didSet { if changing { changes += 1 } }
    }
    @ObservationIgnored private var changes = 0
    /// The list of configs was read, or couldn't be
    @ObservationIgnored public private(set) var hasStarted = false

    public init(
        make: @escaping Make, helper: @escaping @Sendable (EngineFiles) throws -> EngineTransport, defaults: AppDefaults,
        allowed: Bool = true, appVersion: String
    ) {
        self.make = make
        self.helper = helper
        self.defaults = defaults
        self.allowed = allowed
        client = ClientInfo(version: appVersion)
        isOn = allowed && defaults.usesMultipleConfigs
        let first = make(EngineTarget(), .default)
        primary = first
        models = [first]
        follow(first)
    }

    public var isAvailable: Bool { allowed && !configs.isEmpty }

    public var active: AppModel {
        models.first { $0.id == activeID } ?? primary
    }

    public func activate(_ model: AppModel) {
        guard activeID != model.id else { return }
        activeID = model.id
    }

    public func model(_ id: AppModel.ID?) -> AppModel? {
        models.first { $0.id == id }
    }

    /// The model a notification is from
    public func model(named name: ConfigName) -> AppModel? {
        models.first { $0.configName == name }
    }

    public func info(_ model: AppModel) -> ConfigInfo? {
        configs.first { $0.name == model.configName.value }
    }

    public func hasTab(_ model: AppModel) -> Bool { tabs.contains(model.id) }

    public var addable: [AppModel] {
        models.filter { $0.isRunning && !$0.isLocked && $0.engineState == .ready }
    }

    public func title(_ model: AppModel) -> String {
        isOn ? model.configName.display : String(localized: "Youpdated")
    }

    public var defaultTitle: String { defaultName.display }

    public func launch() async {
        tabs = [primary.id]
        await primary.launch()
        start()
    }

    private func start() {
        guard !hasStarted else { return }
        hasStarted = true
        started?()
    }

    public func quit() async {
        await withTaskGroup(of: Void.self) { group in
            for model in models {
                group.addTask { await model.quit() }
            }
        }
    }

    private func follow(_ model: AppModel) {
        model.onReady = { [weak self, weak model] in
            guard let self, let model, model === self.primary else { return }
            // Only the first launch waits for the list here
            guard !self.hasStarted else { return }
            await self.refresh(starting: true)
            self.start()
        }
    }

    /// Reads the list again: when the app becomes active or the config folder changes
    public func refresh() async {
        guard !changing else { return }
        await refresh(starting: false)
    }

    private func refresh(starting: Bool) async {
        guard allowed, let engine = anyEngine(), engine.lists else { return }
        let before = changes
        guard let reply = try? await engine.engine.configs(), before == changes else { return }
        await apply(reply, starting: starting)
    }

    private func anyEngine(except: AppModel? = nil) -> (engine: Engine, lists: Bool)? {
        for model in [primary] + models where model !== except {
            if let engine = model.engine {
                return (engine, model.hello?.ops.contains("configs.list") == true)
            }
        }
        return nil
    }

    private func apply(_ reply: ConfigsReply, starting: Bool = false) async {
        named = reply.configs.first { $0.name == ConfigName.default.value }.map(EngineFiles.init)
        defaultError = reply.defaultError
        defaultName = reply.default.flatMap { ConfigName($0) } ?? .default
        configs = reply.configs.filter { $0.exists || $0.default }
        if isOn {
            await matchModels(starting: starting)
        } else if let error = defaultError {
            if primary.status == nil { primary.failed(error) }
        } else if !starting, primary.isRunning, primary.configName != defaultName || primary.status == nil {
            await primary.stop(locking: false)
            primary.forgetKeyInMemory()
            await primary.launch()
        }
    }

    /// One model for each config, and the default's as `primary`
    private func matchModels(starting: Bool) async {
        var gone = models
        var matched: [AppModel] = []
        var added: [AppModel] = []
        for info in configs {
            guard let name = ConfigName(info.name) else { continue }
            if let model = models.first(where: { $0.configName == name }) {
                gone.removeAll { $0 === model }
                matched.append(model)
                model.target.files = EngineFiles(info)
            } else {
                let model = makeModel(name, EngineFiles(info))
                matched.append(model)
                added.append(model)
            }
        }
        guard !matched.isEmpty else { return }
        let before = primary
        let replaced = gone.contains { $0 === primary }
        let hadTab = hasTab(primary)
        models = inOrder(matched)
        primary = matched.first { $0.configName == defaultName } ?? matched[0]
        for model in matched {
            model.isDefault = model === primary
            model.createsConfig = model === primary
        }
        tabs.removeAll { id in !matched.contains { $0.id == id } }
        for model in added {
            if starting && opensAtLaunch(model) {
                open(model)
            } else if isNeeded(model) {
                start(model)
            }
        }
        if replaced && hadTab { open(primary) }
        for model in gone {
            closeWindow?(model)
            await model.stop(locking: true)
        }
        if starting && !replaced && !opensAtLaunch(primary) && (defaultError == nil || tabs.count > 1) {
            tabs.removeAll { $0 == primary.id }
            if !checksWhenClosed(primary) { await primary.stop(locking: false) }
        }
        if defaultError != nil, primary === before, primary.isRunning, primary.status == nil,
           starting || primary.engineState.failed {
            await primary.stop(locking: false)
            start(primary)
        }
    }

    private func makeModel(_ name: ConfigName, _ files: EngineFiles) -> AppModel {
        let model = make(EngineTarget(files), name)
        model.isDefault = false
        model.createsConfig = false
        model.networkChanged(available: primary.hasNetwork)
        follow(model)
        return model
    }

    private func start(_ model: AppModel) { model.start() }

    private func isNeeded(_ model: AppModel) -> Bool {
        hasTab(model) || checksWhenClosed(model) || combines && !isEncrypted(model)
    }

    /// Starts its engine without giving it a tab, and waits until it's loaded or asks for its passphrase
    public func wake(_ model: AppModel) async {
        if !model.isRunning { await model.launch() }
        for _ in 0..<200 where model.isRunning && !model.engineState.failed && !model.isLocked && !model.inbox.loaded {
            try? await Task.sleep(for: .milliseconds(50))
        }
    }

    public func rest(_ model: AppModel) async {
        guard isOn, model.isRunning, !isNeeded(model) else { return }
        await model.stop(locking: true)
    }

    public enum WakeError: Error, Equatable {
        case locked
        case failed(String)
        case notReady
    }

    /// Runs `body` with the config loaded, starting its engine only for that if it's stopped
    public func awake<T>(_ model: AppModel, _ body: @MainActor (AppModel) async throws -> T) async throws -> T {
        await wake(model)
        do {
            if case .failed(let message) = model.engineState { throw WakeError.failed(message) }
            if isLocked(model) { throw WakeError.locked }
            guard model.engineState == .ready, model.inbox.loaded else { throw WakeError.notReady }
            let result = try await body(model)
            await rest(model)
            return result
        } catch {
            await rest(model)
            throw error
        }
    }

    /// Answers a notification's button, also for a config that's closed. Returns when to show it again
    public func respond(
        _ action: AppModel.NotificationAction, itemIds: [String], url: URL?, config: ConfigName
    ) async -> Date? {
        let model = model(named: config)
        if action == .open, let url { (model ?? primary).platform.open(url) }
        guard let model else { return nil }
        do {
            return try await awake(model) { await $0.respond(action == .open ? .markRead : action, itemIds: itemIds, url: nil) }
        } catch {
            switch action {
            case .open: return nil
            case .markRead:
                showConfig?(model)
                return nil
            case .snooze: return model.currentDate.addingTimeInterval(3600)
            }
        }
    }

    private func inOrder(_ models: [AppModel]) -> [AppModel] {
        let order = defaults.configOrder
        func rank(_ model: AppModel) -> Int { order.firstIndex(of: model.configName.value) ?? order.count }
        return models.sorted { (rank($0), $0.configName) < (rank($1), $1.configName) }
    }

    /// Tabs, menus, and Control-1 to 9 follow the order
    public func move(_ model: AppModel, toPlaceOf other: AppModel) {
        guard let from = models.firstIndex(where: { $0 === model }),
              let to = models.firstIndex(where: { $0 === other }), from != to
        else { return }
        models.insert(models.remove(at: from), at: to)
        defaults.configOrder = models.map(\.configName.value)
    }

    public func shortcut(_ model: AppModel) -> Int? {
        models.firstIndex { $0 === model }.flatMap { $0 < 9 ? $0 + 1 : nil }
    }

    /// The combined view opened or closed
    public func setCombines(_ on: Bool) async {
        guard on != combines else { return }
        combines = on
        for model in models {
            if on && isNeeded(model) { start(model) } else if !on { await rest(model) }
        }
    }

    public var hasSeveral: Bool { isOn && models.count > 1 }

    public var canCombine: Bool { hasSeveral && primary.preferences.showsCombined }

    public var fetchesContributorPictures: Bool { primary.settings.contributorIcons }

    public func setFetchesContributorPictures(_ on: Bool) async {
        for model in [primary] + addable.filter({ $0 !== primary }) where model.settings.contributorIcons != on {
            await model.update(SettingsPatch(contributorIcons: on))
        }
    }

    public var locked: [AppModel] { models.filter(isLocked) }

    public var selfWatchOffer: AppModel? {
        primary.offersSelfWatch && !models.contains { $0.watchesSelf == true } ? primary : nil
    }

    public func open(_ model: AppModel) {
        if !tabs.contains(model.id) { tabs.append(model.id) }
        start(model)
    }

    public func tabClosed(_ model: AppModel) async {
        guard isOn, tabs.contains(model.id) else { return }
        tabs.removeAll { $0 == model.id }
        if activeID == model.id { activeID = nil }
        await rest(model)
    }

    /// Only the default config, unless it's been set
    public func opensAtLaunch(_ model: AppModel) -> Bool {
        _ = optionChanges
        return defaults.opensAtLaunch(model.configName) ?? (model.configName == defaultName)
    }

    public func setOpensAtLaunch(_ on: Bool, _ model: AppModel) {
        defaults.setOpensAtLaunch(on, for: model.configName)
        optionChanges += 1
    }

    public func checksWhenClosed(_ model: AppModel) -> Bool {
        _ = optionChanges
        return defaults.checksWhenClosed(model.configName) ?? !isEncrypted(model)
    }

    public func setChecksWhenClosed(_ on: Bool, _ model: AppModel) async {
        defaults.setChecksWhenClosed(on, for: model.configName)
        optionChanges += 1
        if on { start(model) } else { await rest(model) }
    }

    public func isEncrypted(_ model: AppModel) -> Bool {
        model.status?.encrypted.any ?? info(model)?.encrypted ?? false
    }

    public func isLocked(_ model: AppModel) -> Bool {
        model.isRunning ? model.isLocked : isEncrypted(model)
    }

    public var unread: Int {
        models.reduce(0) { $0 + (isLocked($1) || !$1.isRunning ? 0 : $1.unread) }
    }

    public var menuBarState: MenuBarState {
        guard isOn else { return primary.menuBarState }
        let states = models.filter(\.isRunning).map(\.menuBarState)
        for state in [MenuBarState.checking, .paused, .offline, .problems] where states.contains(state) {
            return state
        }
        return states.contains(.idle) || states.isEmpty ? .idle : .locked
    }

    /// Youpdated's own update, from whichever config follows it
    public var appUpdate: (update: AppUpdate, model: AppModel)? {
        for model in [primary] + models {
            if let update = model.appUpdate { return (update, model) }
        }
        return nil
    }

    public var canLock: Bool { models.contains(where: \.canLock) }

    public func lockAll() async {
        for model in models { await model.lock() }
    }

    public func checkAll() async {
        await withTaskGroup(of: Void.self) { group in
            for model in models where model.isRunning {
                group.addTask { await model.checkNow() }
            }
        }
    }

    public func pause(_ option: PauseOption) {
        for model in models { model.pause(option) }
    }

    public func resume() async {
        await withTaskGroup(of: Void.self) { group in
            // Stopped ones too
            for model in models {
                group.addTask { await model.resume() }
            }
        }
    }

    public func networkChanged(available: Bool) {
        for model in models { model.networkChanged(available: available) }
    }

    public func willSleep() {
        for model in models { model.willSleep() }
    }

    public func didWake() async {
        await withTaskGroup(of: Void.self) { group in
            for model in models where model.isRunning {
                group.addTask { await model.didWake() }
            }
        }
    }

    public func screenLocked() async {
        for model in models { await model.screenLocked() }
    }

    public enum ChangeError: Error, LocalizedError {
        case invalidName
        case taken(ConfigName)
        case unavailable
        case notOpen(ConfigName)

        public var errorDescription: String? {
            switch self {
            case .invalidName:
                String(localized: "Use up to \(ConfigName.maxLength) letters, numbers, hyphens, or underscores, starting with a letter or number.")
            case .taken(let name):
                String(localized: "There's already a config named \(name.display).")
            case .unavailable:
                String(localized: "This Youpdated engine can't change configs.")
            case .notOpen(let name):
                String(localized: "Open and unlock \(name.display) first.")
            }
        }
    }

    public func turnOn() async {
        guard allowed, !isOn else { return }
        isOn = true
        defaults.usesMultipleConfigs = true
        await refresh(starting: false)
    }

    public var otherTabs: [AppModel] {
        models.filter { $0 !== primary && hasTab($0) }
    }

    /// Keeps every file, and shows only the default config
    public func turnOff() async {
        guard isOn else { return }
        isOn = false
        combines = false
        defaults.usesMultipleConfigs = false
        let others = models.filter { $0 !== primary }
        models = [primary]
        activeID = nil
        primary.target.files = nil
        tabs = [primary.id]
        for model in others { closeWindow?(model) }
        start(primary)
        await withTaskGroup(of: Void.self) { group in
            for model in others {
                group.addTask { await model.stop(locking: true) }
            }
        }
    }

    public func makeDefault(_ name: ConfigName) async throws {
        let before = primary, pictures = fetchesContributorPictures
        try await using(except: nil) { _ = try await $0.setDefaultConfig(name) }
        await refresh(starting: false)
        if isOn && !primary.isRunning && checksWhenClosed(primary) { start(primary) }
        if isOn && primary !== before && addable.contains(where: { $0 === primary }) {
            await setFetchesContributorPictures(pictures)
        }
    }

    public func check(_ typed: String, renaming: AppModel? = nil) throws -> ConfigName {
        guard let name = ConfigName(typed) else { throw ChangeError.invalidName }
        if name != renaming?.configName, name == .default || configs.contains(where: { $0.name == name.value }) {
            throw ChangeError.taken(name)
        }
        return name
    }

    /// A new config with its own history, in a tab. Encrypted if there's a passphrase
    @discardableResult
    public func create(_ typed: String, passphrase: String? = nil, remember: Bool = false) async throws -> AppModel {
        let name = try check(typed)
        guard isOn, let named else { throw ChangeError.unavailable }
        changing = true
        defer { changing = false }
        let model = makeModel(name, named.sibling(name))
        model.createsConfig = true
        await model.launch()
        model.createsConfig = false
        guard model.status?.configExists == true else {
            let detail = model.appProblems.last?.detail
            await model.stop(locking: false)
            throw EngineError(code: .ioError, message: detail ?? String(localized: "Couldn't create a config."))
        }
        models = inOrder(models + [model])
        tabs.append(model.id)
        var failure: Error?
        if let passphrase, case .failed(let message) = await model.encrypt(passphrase: passphrase, remember: remember) {
            failure = EngineError(code: .ioError, message: String(localized: "\(name.display) was created, but not encrypted: \(message)"))
        }
        await refresh(starting: false)
        if let failure { throw failure }
        return model
    }

    /// Renames the config, its history, and what the app store for it
    public func rename(_ model: AppModel, to typed: String) async throws {
        let name = try check(typed, renaming: model)
        let old = model.configName
        guard name != old, old != .default else { return }
        changing = true
        defer { changing = false }
        let wasRunning = model.isRunning
        if wasRunning { await model.stop(locking: false) }
        do {
            try await using(except: model) { _ = try await $0.renameConfig(old, to: name) }
        } catch {
            if wasRunning { start(model) }
            throw error
        }
        let key = model.platform.storedKey(for: old)
        if let key {
            model.platform.storeKey(key, for: name)
            model.platform.storeKey(nil, for: old)
        }
        defaults.move(from: old, to: name)
        defaults.configOrder = defaults.configOrder.map { $0 == old.value ? name.value : $0 }
        if let named { model.target.files = named.sibling(name) }
        model.configName = name
        if defaultName == old { defaultName = name }
        optionChanges += 1
        if wasRunning { start(model) }
        await refresh(starting: false)
    }

    /// Deletes the config and its history
    public func remove(_ model: AppModel) async throws {
        let name = model.configName
        guard name != .default else { return }
        changing = true
        defer { changing = false }
        let wasRunning = model.isRunning
        if wasRunning { await model.stop(locking: false) }
        // Read by the engine that removed it
        var left: ConfigsReply?
        do {
            try await using(except: model) {
                _ = try await $0.removeConfig(name)
                left = try? await $0.configs()
            }
        } catch {
            if wasRunning { start(model) }
            throw error
        }
        forgetOptions(name, model)
        if let left { await apply(left) }
        if primary !== model && !primary.isRunning && (hasTab(primary) || checksWhenClosed(primary)) { start(primary) }
    }

    private func forgetOptions(_ name: ConfigName, _ model: AppModel) {
        model.platform.storeKey(nil, for: name)
        defaults.forget(name)
        defaults.configOrder.removeAll { $0 == name.value }
        optionChanges += 1
    }

    /// How to open a config for a merge: the key it's unlocked with, or a passphrase
    public func mergeSource(_ model: AppModel, passphrase: String = "") -> MergeSource? {
        if !isEncrypted(model) { return MergeSource(name: model.configName) }
        if !passphrase.isEmpty { return MergeSource(name: model.configName, passphrase: passphrase) }
        return model.unlockedKey.map { MergeSource(name: model.configName, key: $0) }
    }

    public func previewMerge(_ sources: [MergeSource], into target: AppModel) async throws -> [MergedConfig] {
        guard let engine = mergeEngine(target) else { throw ChangeError.notOpen(target.configName) }
        return try await engine.mergeConfigs(sources, test: true).merged
    }

    public func canMerge(into target: AppModel) -> Bool { mergeEngine(target) != nil }

    private func mergeEngine(_ target: AppModel) -> Engine? {
        target.isLocked || target.engineState != .ready ? nil : target.engine
    }

    @discardableResult
    public func merge(
        _ sources: [MergeSource], into target: AppModel, delete: Bool, allowPlaintext: Bool
    ) async throws -> [MergedConfig] {
        guard let engine = mergeEngine(target) else { throw ChangeError.notOpen(target.configName) }
        changing = true
        defer { changing = false }
        let merging = models.filter { model in sources.contains { $0.name == model.configName } }
        let wereRunning = merging.filter(\.isRunning)
        // The sources hold their keys already, so their engines can stop before the files change
        for model in wereRunning { await model.stop(locking: false) }
        let merged: [MergedConfig]
        do {
            merged = try await engine.mergeConfigs(sources, delete: delete, allowPlaintext: allowPlaintext).merged
        } catch {
            for model in wereRunning { start(model) }
            throw error
        }
        for model in merging {
            if merged.contains(where: { $0.name == model.configName.value && $0.deleted }) {
                forgetOptions(model.configName, model)
            } else if wereRunning.contains(where: { $0 === model }) {
                start(model)
            }
        }
        await target.reload()
        await refresh(starting: false)
        return merged
    }

    private func using(except: AppModel?, _ body: (Engine) async throws -> Void) async throws {
        if let found = anyEngine(except: except) {
            guard found.lists else { throw ChangeError.unavailable }
            return try await body(found.engine)
        }
        guard let named else { throw ChangeError.unavailable }
        let supervisor = EngineSupervisor(launch: { [helper] in try helper(named) }, client: client)
        let (engine, hello) = try await supervisor.start()
        do {
            guard hello.ops.contains("configs.list") else { throw ChangeError.unavailable }
            try await body(engine)
        } catch {
            await supervisor.stop()
            throw error
        }
        await supervisor.stop()
    }
}

extension EngineFiles {
    func sibling(_ name: ConfigName) -> EngineFiles {
        EngineFiles(
            config: URL(filePath: config).deletingLastPathComponent().appending(path: "\(name.value).yaml").path,
            history: URL(filePath: history).deletingLastPathComponent().appending(path: "\(name.value)-state.sqlite3").path)
    }
}
