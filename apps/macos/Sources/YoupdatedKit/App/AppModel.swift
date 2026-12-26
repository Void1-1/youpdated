import Foundation
import Observation
import os

public enum EngineState: Hashable, Sendable {
    case starting
    case ready
    /// Can't run: missing, incompatible, or won't start
    case failed(String)
}

/// app's state, shared by menu bar item, window, Settings
@MainActor
@Observable
public final class AppModel: Identifiable {
    public nonisolated let id = UUID()
    public let inbox: InboxModel
    public let sources: SourcesModel
    public let feed: FeedModel
    public let add: AddModel
    public let icons: IconStore
    public let defaults: AppDefaults
    public let platform: AppPlatform
    public let appVersion: String

    public internal(set) var configName: ConfigName {
        didSet { defaults.config = configName }
    }
    public internal(set) var isDefault = true
    public private(set) var isRunning = false
    @ObservationIgnored private var launches = 0
    @ObservationIgnored private var launching: Task<Void, Never>?
    public private(set) var engineState: EngineState = .starting
    public private(set) var hello: HelloReply?
    public private(set) var status: StatusReply?
    public private(set) var settings: Settings = .defaults
    public private(set) var privacy: Privacy?
    /// The config's webhooks and commands
    public private(set) var notify: Notify?
    public internal(set) var unread = 0
    public private(set) var isChecking = false
    public private(set) var progress: ProgressEvent?
    public private(set) var lastCheck: Date?
    /// Source errors and failed webhooks or commands from the last check
    public private(set) var problems: [Problem] = []
    public private(set) var appProblems: [AppProblem] = []
    public private(set) var pause: Pause
    /// macOS has a network, until it says otherwise
    public private(set) var hasNetwork = true
    /// The last check couldn't connect to anything
    private var isUnreachable = false
    /// Settings → View, in UserDefaults
    public var viewOptions: ViewOptions {
        get { preferences.viewOptions }
        set { preferences.viewOptions = newValue }
    }
    public var hidesSelfWatchSuggestions: Bool {
        get { preferences.hidesSelfWatchSuggestions }
        set { preferences.hidesSelfWatchSuggestions = newValue }
    }
    /// Settings → General, in UserDefaults
    public var presence: AppPresence {
        get { preferences.presence }
        set { preferences.presence = newValue }
    }
    /// Settings → View → App Icons, in UserDefaults
    public var appIcon: AppIconOptions {
        get { preferences.appIcon }
        set { preferences.appIcon = newValue }
    }
    /// Settings → Privacy, in UserDefaults
    public var autoLock: AutoLock {
        get { preferences.autoLock }
        set { preferences.autoLock = newValue }
    }

    /// The passphrase prompt is up
    public private(set) var needsPassphrase = false
    public private(set) var passphraseError: String?
    /// The default config doesn't watch Youpdated, and "Not Now" wasn't chosen
    public var offersSelfWatch: Bool {
        isDefault && watchesSelf == false && status?.selfWatch == .absent && !settings.selfWatchDeclined
            && !declinedSelfWatch && !hidesSelfWatchSuggestions
    }
    /// "Not Now", before the setting is saved
    private var declinedSelfWatch = false
    public var watchesSelf: Bool? { sources.loaded ? sources.selfTarget != nil : nil }
    /// "Checks are also running from the command line..."
    public private(set) var showsCLINotice = false
    /// The config is empty -> show the 'add' box in inbox
    public private(set) var isFirstRun = false
    /// `user_agent: youpdated` on an encrypted, proxied setup isn't confirmed
    public var needsUserAgentConfirmation: Bool { status?.namedUserAgent == .unconfirmed }

    @ObservationIgnored public let preferences: AppPreferences
    @ObservationIgnored public let target: EngineTarget
    @ObservationIgnored var createsConfig = true
    @ObservationIgnored var onReady: (() async -> Void)?
    @ObservationIgnored let supervisor: EngineSupervisor
    @ObservationIgnored private let now: @Sendable () -> Date
    @ObservationIgnored public let calendar: Calendar
    /// The setup's key from `key.get`
    @ObservationIgnored private var key: String?
    /// Locked with Lock, by hand or by itself
    public private(set) var lockedByUser = false
    /// A stored key became stale (`youpdated passphrase` made a new one)
    public private(set) var remembersByDefault = false
    @ObservationIgnored private var scheduler: Task<Void, Never>?
    @ObservationIgnored private var idleWatch = IdleWatch()
    @ObservationIgnored private var idleLooks: Task<Void, Never>?
    /// A check didn't finish, so one is due whenever the last was. These two decide `nextCheck`, so are observed
    private var owesCheck = false
    /// Nothing runs by itself before this
    private var holdUntil: Date?
    /// Checks in a row that didn't finish
    @ObservationIgnored private var failures = 0
    /// The same for looking up pending additions
    @ObservationIgnored private var pendingHold: Date?
    @ObservationIgnored private var pendingFailures = 0
    /// The digest that's due couldn't reach its webhooks
    @ObservationIgnored private var digestWaits = false
    /// Something has answered since, so a webhook that still can't be reached is the issue
    @ObservationIgnored private var digestLastTry = false
    @ObservationIgnored private var digestHold: Date?
    @ObservationIgnored private var digestFailures = 0
    @ObservationIgnored private var sendingDigest = false
    private static let log = Logger(subsystem: "Youpdated", category: "app")

    public init(
        launch: @escaping EngineSupervisor.Launch,
        platform: AppPlatform,
        defaults: AppDefaults = AppDefaults(),
        preferences: AppPreferences? = nil,
        target: EngineTarget = EngineTarget(),
        configName: ConfigName = .default,
        appVersion: String,
        now: @escaping @Sendable () -> Date = { Date() },
        calendar: Calendar = .current,
        sleep: @escaping EngineSupervisor.Sleep = { try await Task.sleep(for: $0) }
    ) {
        self.platform = platform
        self.defaults = defaults
        self.preferences = preferences ?? AppPreferences(defaults)
        self.target = target
        self.configName = configName
        defaults.config = configName
        self.appVersion = appVersion
        self.now = now
        self.calendar = calendar
        pause = defaults.pause.settled(at: now())
        inbox = InboxModel()
        sources = SourcesModel()
        feed = FeedModel()
        add = AddModel()
        icons = IconStore()
        supervisor = EngineSupervisor(
            launch: launch, client: ClientInfo(version: appVersion), sleep: sleep, now: now)
        inbox.app = self
        sources.app = self
        feed.app = self
        add.app = self
        icons.app = self
        supervisor.onEvent = { [weak self] event in self?.received(event) }
        supervisor.onProblem = { [weak self] problem in
            AppLog.shared.write("\(problem.title) \(problem.detail)")
            self?.appProblems.append(problem)
        }
        supervisor.onReady = { [weak self] _, hello in
            self?.hello = hello
            await self?.engineReady()
        }
        self.preferences.onAutoLockChange { [weak self] in
            guard let self else { return false }
            if self.isRunning { self.watchIdle() }
            return true
        }
    }

    public var engine: Engine? { supervisor.engine }

    /// model's clock, so relative times agree with the schedule
    public var currentDate: Date { now() }

    /// The engine gives the app a key to remember instead of the passphrase
    public var supportsKeys: Bool { hello?.ops.contains("key.get") == true }

    /// "Remember on this computer" is enabled
    public var remembersKey: Bool { storedKey != nil }

    private var storedKey: String? { platform.storedKey(for: configName) }

    private func storeKey(_ key: String?) {
        platform.storeKey(key, for: configName)
    }

    /// What `configs.merge` opens it with while it's unlocked
    var unlockedKey: String? { isLocked ? nil : key }

    public func setRemembered(_ on: Bool) {
        storeKey(on ? key : nil)
    }

    public var menuBarState: MenuBarState {
        if needsPassphrase || status?.locked == true { return .locked }
        if isChecking { return .checking }
        if pause.isActive(at: now()) { return .paused }
        if connection != .online && !engineState.failed { return .offline }
        if hasProblems { return .problems }
        return .idle
    }

    public var connection: Connection {
        if !hasNetwork { return .offline }
        return isUnreachable ? .unreachable : .online
    }

    public var hasProblems: Bool {
        !problems.isEmpty || !appProblems.isEmpty || status?.configError != nil || engineState.failed
    }

    public var problemCount: Int {
        problems.count + appProblems.count + (status?.configError == nil ? 0 : 1) + (engineState.failed ? 1 : 0)
    }

    /// Newest unread rows
    public func recentUnread(limit: Int = 5) -> [InboxRow] {
        let rows = InboxModel.sections(inbox.items, sort: .newest, source: nil).first { $0.kind == .new }?.rows ?? []
        return Array(rows.prefix(limit))
    }

    public var appUpdate: AppUpdate? {
        AppUpdate.available(in: inbox.items, current: appVersion)
    }

    public var engineVersion: String? {
        guard let hello else { return nil }
        return hello.commit.map { "\(hello.engine) (\($0))" } ?? hello.engine
    }

    /// nil while paused until resumed. Without a network, it waits for one
    public var nextCheck: Date? {
        let next = Schedule.nextCheck(
            lastRun: owesCheck ? nil : lastCheck, interval: settings.checkInterval, pause: pause, now: now())
        return next.map { max($0, holdUntil ?? $0) }
    }

    /// Starts the engine and all setup, or waits for a launch that's already going
    public func launch() async {
        start()
        await launching?.value
    }

    /// `isRunning` at once, so that a second start or a stop right after knows about this one
    func start() {
        guard !isRunning else { return }
        isRunning = true
        pause = defaults.pause.settled(at: now())
        watchIdle()
        engineState = .starting
        launches += 1
        let launch = launches
        launching = Task { await connect(launch) }
    }

    private func connect(_ launch: Int) async {
        guard isRunning, launch == launches else { return }  // stopped before it began
        do {
            let (_, hello) = try await supervisor.start()
            self.hello = hello
        } catch {
            guard isRunning, launch == launches else { return }  // stopped meanwhile
            engineState = .failed(SourcesModel.message(for: error))
            return
        }
        await engineReady()
    }

    /// Sends `shutdown` before the app quits
    public func quit() async {
        isRunning = false
        scheduler?.cancel()
        idleLooks?.cancel()
        await supervisor.stop()
    }

    /// Stops the engine and drops what it showed, until the next `launch`
    /// `locking` also locks an encrypted config, so that opening it again asks for the passphrase/Touch ID
    func stop(locking: Bool) async {
        if locking {
            if status?.encrypted.any == true { lockedByUser = true }
            key = nil
        }
        needsPassphrase = false
        passphraseError = nil
        unread = 0
        forgetUnlocked()
        status = nil
        settings = .defaults
        lastCheck = nil
        isFirstRun = false
        engineState = .starting
        await quit()
    }

    func forgetKeyInMemory() {
        key = nil
        lockedByUser = false
    }

    func failed(_ message: String) {
        engineState = .failed(message)
    }

    func reload() async {
        await configChanged()
        await inbox.reload()
        await sources.reloadPending()
    }

    func withdraw(_ itemIds: [String]) {
        platform.withdraw(itemIds: itemIds, config: configName)
    }

    private func notifications(_ alerts: [Alert], items: [InboxItem]) -> [NotificationContent] {
        AlertComposer.compose(alerts, items: items, currentVersion: appVersion).map { $0.from(configName) }
    }

    /// After (re)start: unlock if needed, then load and schedule
    func engineReady() async {
        guard isRunning else { return }
        engineState = .ready
        let known = await refreshStatus()
        await onReady?()
        guard known, isRunning else { return }
        if status?.locked == true {
            if let known = key ?? (lockedByUser ? nil : storedKey) {
                await unlock(key: known)
            } else {
                needsPassphrase = true
            }
            return
        }
        await unlocked()
    }

    /// Unlocks with a passphrase from the prompt. `remember` stores the key it gives, or forgets a stored one
    @discardableResult
    public func unlock(_ passphrase: String, remember: Bool?) async -> Bool {
        guard let engine else { return false }
        passphraseError = nil
        do {
            _ = try await engine.unlock(passphrase: passphrase)
        } catch let error as EngineError where error.code == .wrongPassphrase {
            passphraseError = String(localized: "That passphrase didn't unlock Youpdated.")
            needsPassphrase = true
            return false
        } catch {
            passphraseError = SourcesModel.message(for: error)
            needsPassphrase = true
            return false
        }
        key = supportsKeys ? (try? await engine.keyGet())?.key : nil
        if let remember {
            storeKey(remember ? key : nil)
        }
        remembersByDefault = false
        lockedByUser = false
        needsPassphrase = false
        await refreshStatus()
        await unlocked()
        return true
    }

    /// Unlocks with a key from `key.get`
    @discardableResult
    private func unlock(key known: String) async -> Bool {
        guard let engine else { return false }
        passphraseError = nil
        do {
            _ = try await engine.unlock(key: known)
        } catch let error as EngineError where [.staleKey, .wrongPassphrase, .badRequest].contains(error.code) {
            forgetKey()
            needsPassphrase = true
            return false
        } catch {
            passphraseError = SourcesModel.message(for: error)
            needsPassphrase = true
            return false
        }
        key = known
        lockedByUser = false
        needsPassphrase = false
        await refreshStatus()
        await unlocked()
        return true
    }

    private func forgetKey() {
        if storedKey != nil {
            storeKey(nil)
            remembersByDefault = true
        }
        key = nil
    }

    public var supportsEncryption: Bool { hello?.ops.contains("encryption.enable") == true }

    /// Settings can encrypt: the engine has the ops, and the `cryptography` package needed
    public var canEncrypt: Bool { supportsEncryption && hello?.encryption == true }

    /// The engine has the ops but not `cryptography`, and nothing is encrypted yet. Only an engine from the
    /// command line (`YOUPDATED_ENGINE`) can be missing it
    public var needsEncryptionExtra: Bool {
        supportsEncryption && hello?.encryption == false && status?.encrypted.any != true
    }

    public enum EncryptionOutcome: Equatable, Sendable {
        case done
        case wrongPassphrase
        case failed(String)
    }

    /// Encrypts the setup. `remember` keeps the key
    public func encrypt(passphrase: String, remember: Bool) async -> EncryptionOutcome {
        await changingEncryption { engine in
            _ = try await engine.encryptionEnable(passphrase: passphrase)
            self.key = self.supportsKeys ? (try? await engine.keyGet())?.key : nil
            self.storeKey(remember ? self.key : nil)
        }
    }

    /// A new passphrase and key
    public func changePassphrase(current: String, new: String) async -> EncryptionOutcome {
        await changingEncryption { engine in
            _ = try await engine.encryptionChange(passphrase: current, newPassphrase: new)
            let remembered = self.storedKey != nil
            self.key = self.supportsKeys ? (try? await engine.keyGet())?.key : nil
            self.storeKey(remembered ? self.key : nil)
        }
    }

    /// Writes the config and history back in plain text, and forgets the key
    public func decrypt(passphrase: String) async -> EncryptionOutcome {
        await changingEncryption { engine in
            _ = try await engine.encryptionDisable(passphrase: passphrase)
            self.key = nil
            self.storeKey(nil)
        }
    }

    private func changingEncryption(_ change: (Engine) async throws -> Void) async -> EncryptionOutcome {
        guard let engine else { return .failed(String(localized: "Youpdated isn't running.")) }
        do {
            try await change(engine)
        } catch let error as EngineError where error.code == .wrongPassphrase {
            return .wrongPassphrase
        } catch let error as EngineError where error.code == .busy {
            return .failed(String(localized: "A check is running. Try again after it's done."))
        } catch {
            return .failed(SourcesModel.message(for: error))
        }
        remembersByDefault = false
        await refreshStatus()
        return .done
    }

    public var isLocked: Bool { needsPassphrase || status?.locked == true }

    public var offersLock: Bool {
        status?.encrypted.any == true && hello?.ops.contains("lock") == true
    }

    public var canLock: Bool {
        offersLock && engine != nil && !needsPassphrase && status?.locked == false
    }

    public var canUnlockWithStoredKey: Bool {
        lockedByUser && needsPassphrase && storedKey != nil
    }

    public func lock() async {
        guard canLock, let engine else { return }
        scheduler?.cancel()
        scheduler = nil
        lockedByUser = true
        needsPassphrase = true
        passphraseError = nil
        key = nil
        forgetUnlocked()
        do {
            _ = try await engine.lock()
        } catch {
            // The engine still has the key
            report(error, doing: String(localized: "Couldn't lock Youpdated."))
            isRunning = false
            await supervisor.stop()
            await launch()
            return
        }
        await refreshStatus()
    }

    @discardableResult
    public func unlockWithStoredKey() async -> Bool {
        guard canUnlockWithStoredKey,
              await platform.authenticate(reason: String(localized: "unlock Youpdated")),
              let stored = storedKey
        else { return false }
        return await unlock(key: stored)
    }

    private func forgetUnlocked() {
        inbox.forget()
        sources.forget()
        feed.forget()
        add.reset()
        icons.clear()
        privacy = nil
        notify = nil
        problems = []
        progress = nil
        showsCLINotice = false
    }

    private func unlocked() async {
        guard let engine, let status else { return }
        if !status.configExists {
            guard createsConfig else {
                return failed(String(localized: "There's no config named \(configName.value) anymore."))
            }
            do {
                _ = try await engine.initConfig(selfWatch: isDefault)
                isFirstRun = isDefault
                await refreshStatus()
            } catch {
                report(error, doing: String(localized: "Couldn't create a config."))
                return
            }
        }
        do {
            settings = try await engine.settings()
        } catch {
            report(error, doing: String(localized: "Couldn't read Settings."))
        }
        await loadPrivacy()
        await loadNotify()
        noteCLIRuns()
        if let reply = try? await engine.problems() {
            problems = reply.problems
        }
        await inbox.reload()
        await sources.reload()
        await sources.reloadPending()
        startScheduler()
        await tick()
    }

    @discardableResult
    func refreshStatus() async -> Bool {
        guard let engine else { return false }
        do {
            let status = try await engine.status()
            guard isRunning else { return false }
            self.status = status
            if let path = status.configPath { configName = ConfigName(path: path) ?? .default }
            lastCheck = status.lastRun
            if let counts = status.counts { unread = counts.unread }
            return true
        } catch {
            report(error, doing: String(localized: "Couldn't read Youpdated's status."))
            return false
        }
    }

    /// Whichever check runs first marks items seen, so a scheduled CLI check hides updates
    private func noteCLIRuns() {
        if status?.lastRunBy == .cli && !settings.cliNoticeShown {
            showsCLINotice = true
        }
    }

    public func checkNow(targets: [TargetKey]? = nil) async {
        guard let engine, !isChecking, !needsPassphrase else { return }
        isChecking = true
        progress = nil
        defer {
            isChecking = false
            progress = nil
        }
        if targets == nil {
            await refreshStatus()
            noteCLIRuns()
        }
        do {
            let reply = try await engine.check(targets: targets)
            if needsPassphrase { return }
            if reply.unreachable == true {
                couldNotConnect(reply, partial: targets != nil)
            } else {
                connected()
                if targets == nil { owesCheck = false }
                await handle(reply, partial: targets != nil)
            }
        } catch let error as EngineError {
            switch error.code {
            case .busy:
                break
            case .historyBusy:
                // the CLI is checking; try again in a bit
                owesCheck = true
                holdUntil = now().addingTimeInterval(300)
                restartScheduler()
            case .locked:
                needsPassphrase = true
            case .staleKey:
                forgetKey()
                needsPassphrase = true
            case .userAgentUnconfirmed:
                await refreshStatus()
            case .proxyUnreachable where !hasNetwork:
                // The proxy isn't the issue
                owesCheck = true
            default:
                report(error, doing: String(localized: "The check didn't finish."))
                holdOff()
            }
        } catch {
            report(error, doing: String(localized: "The check didn't finish."))
            holdOff()
        }
    }

    /// A check that's still due isn't tried again right away
    private func holdOff() {
        failures += 1
        holdUntil = now().addingTimeInterval(Backoff.delay(after: failures, interval: settings.checkInterval))
        restartScheduler()
    }

    /// Something answered
    private func connected() {
        isUnreachable = false
        failures = 0
        holdUntil = nil
        pendingHold = nil
        pendingFailures = 0
        sources.lookupFailed = false
        if digestWaits {
            digestLastTry = true
            digestHold = now()
        }
    }

    /// The engine recorded nothing, so the last check and its problems stay
    private func couldNotConnect(_ reply: CheckReply, partial: Bool) {
        if partial && connection == .online {
            // One target's server being down says nothing about the rest
            problems = (problems + reply.errors).uniqued()
            return
        }
        owesCheck = true
        // Without a network it waits for one, however long that takes
        guard hasNetwork else { return restartScheduler() }
        isUnreachable = true
        holdOff()
    }

    /// macOS gained, lost, or changed networks
    public func networkChanged(available: Bool) {
        let returned = available && !hasNetwork
        hasNetwork = available
        if returned || (available && isUnreachable) {
            let settled = now().addingTimeInterval(Backoff.settle)
            failures = 0
            holdUntil = settled
            pendingFailures = 0
            pendingHold = settled
        }
        if available && digestWaits {
            digestFailures = 0
            digestHold = now().addingTimeInterval(Backoff.settle)
        }
        sources.lookupFailed = false
        restartScheduler()
    }

    func pendingAdded() {
        if (pendingHold ?? now()) <= now() { holdPending() }
        restartScheduler()
    }

    private func holdPending() {
        pendingFailures += 1
        pendingHold = now().addingTimeInterval(Backoff.delay(after: pendingFailures, interval: settings.checkInterval))
    }

    /// Adds what was followed without a connection: everything waiting, or one the user retries
    public func addPending(_ only: PendingItem? = nil) async {
        let result = await sources.resolvePending(only: only)
        if result.connected { connected() }
        if result.waiting && (pendingHold ?? now()) <= now() { holdPending() }
        if !result.added.isEmpty {
            await checkNow(targets: result.added)
        }
        restartScheduler()
    }

    private func handle(_ reply: CheckReply, partial: Bool) async {
        lastCheck = reply.checkedAt
        unread = reply.unread
        let found = reply.errors + reply.notifyFailures
        if partial {
            problems = (problems + found).uniqued()
        } else {
            problems = found
            appProblems.removeAll { $0.date < reply.checkedAt.addingTimeInterval(-86400) }
        }
        platform.post(notifications(reply.alerts, items: reply.items))
        inbox.merge(reply.items)
        feed.settle()
        icons.forgetMisses()
        await inbox.reload()
        await sources.reload()
        await writeSnapshot()
        restartScheduler()
    }

    private func received(_ event: EngineEvent) {
        switch event {
        case .progress(let progress) where isChecking:
            self.progress = progress
        case .icon(let keys):
            Task { await icons.arrived(keys) }
        default:
            break
        }
    }

    public func pause(_ option: PauseOption) {
        pause = option.pause(from: now(), calendar: calendar)
        defaults.pause = pause
        restartScheduler()
    }

    public func resume() async {
        pause = .none
        defaults.pause = .none
        restartScheduler()
        await tick()
    }

    /// After wake: lock if it went unused long enough, check if one is due, and send any digests missed
    public func didWake() async {
        if let limit = idleLimit, idleWatch.woke(now: now(), limit: limit) {
            await lock()
        }
        await tick()
    }

    /// Before the Mac sleeps
    public func willSleep() {
        idleWatch.sleeping(now: now(), idle: platform.idleTime())
    }

    public func screenLocked() async {
        guard autoLock.onScreenLock else { return }
        await lock()
    }

    private var idleLimit: TimeInterval? {
        autoLock.idleMinutes > 0 ? TimeInterval(autoLock.idleMinutes * 60) : nil
    }

    func lookForIdle() async {
        guard let limit = idleLimit else { return }
        if idleWatch.look(now: now(), idle: platform.idleTime(), limit: limit) {
            await lock()
        }
    }

    /// Looks every minute while Lock when idle is on
    private func watchIdle() {
        idleLooks?.cancel()
        idleLooks = nil
        guard idleLimit != nil else { return }
        idleLooks = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(60))
                guard !Task.isCancelled, let self else { return }
                await self.lookForIdle()
            }
        }
    }

    /// Runs a due check and a due digest
    public func tick() async {
        guard engine != nil, !needsPassphrase, status?.locked != true, !needsUserAgentConfirmation else { return }
        pause = pause.settled(at: now())
        if hasNetwork {
            if sources.hasWaiting && (pendingHold ?? now()) <= now() {
                await addPending()
            }
            if let next = nextCheck, next <= now() {
                await checkNow()
            }
        }
        await sendDigestIfDue()
    }

    private func sendDigestIfDue() async {
        guard let time = settings.digestTime, let engine else { return }
        guard defaults.lastDigest != nil else {
            defaults.lastDigest = now()
            return
        }
        guard DigestSchedule.isMissed(lastSent: defaults.lastDigest, now: now(), time: time, calendar: calendar) else {
            return
        }
        guard !sendingDigest, (digestHold ?? now()) <= now(), hasNetwork || !digestWaits else { return }
        sendingDigest = true
        digestHold = nil
        defer {
            sendingDigest = false
            restartScheduler()
        }
        do {
            let reply = try await engine.sendDigest(wait: sources.canAddPending && !digestLastTry)
            if reply.unreachable == true {
                digestWaits = true
                holdDigest()
                return
            }
            digestWaits = false
            digestLastTry = false
            digestFailures = 0
            defaults.lastDigest = now()
            problems = (problems + reply.notifyFailures).uniqued()
            platform.post(notifications(reply.alerts, items: reply.items))
        } catch let error as EngineError where error.code == .userAgentUnconfirmed {
            await refreshStatus()
        } catch {
            report(error, doing: String(localized: "Couldn't send the digest."))
            holdDigest()
        }
    }

    private func holdDigest() {
        digestFailures += 1
        digestHold = now().addingTimeInterval(Backoff.delay(after: digestFailures, interval: settings.checkInterval))
    }

    private func startScheduler() {
        restartScheduler()
    }

    private func restartScheduler() {
        scheduler?.cancel()
        guard engine != nil else { return }
        scheduler = Task { [weak self] in
            while !Task.isCancelled {
                guard let wait = self?.secondsUntilNextTick() else { return }
                try? await Task.sleep(for: .seconds(wait))
                if Task.isCancelled { return }
                await Task { await self?.tick() }.value
            }
        }
    }

    /// Seconds until the next check, digest, pause end, retry (between 1 and 3600)
    func secondsUntilNextTick() -> Double {
        let current = now()
        var moments: [Date] = []
        if hasNetwork {
            if let next = nextCheck { moments.append(next) }
            if sources.hasWaiting { moments.append(pendingHold ?? current) }
        }
        if case .until(let end) = pause { moments.append(end) }
        if let time = settings.digestTime, let next = DigestSchedule.next(after: current, time: time, calendar: calendar) {
            moments.append(next)
            if let digestHold, hasNetwork || !digestWaits { moments.append(digestHold) }
        }
        let soonest = moments.min().map { $0.timeIntervalSince(current) } ?? 3600
        return min(max(soonest, 1), 3600)
    }

    public func update(_ patch: SettingsPatch) async {
        guard let engine else { return }
        if case .some(.some) = patch.digestTime, settings.digestTime == nil {
            // turning the digest on doesn't send one for an earlier time
            defaults.lastDigest = now()
            digestWaits = false
            digestLastTry = false
            digestHold = nil
            digestFailures = 0
        }
        do {
            settings = try await engine.setSettings(patch)
            if !settings.showIcons { icons.clear() }
            if !settings.contributorIcons { icons.clearAvatars() }
            if patch.addButtons == false { await inbox.reload() }
        } catch {
            report(error, doing: String(localized: "Couldn't save Settings."))
        }
        restartScheduler()
    }

    public func watchSelf() async {
        guard let engine else { return }
        do {
            _ = try await engine.initConfig(selfWatch: true)
            await refreshStatus()
            await sources.reload()
            if let target = sources.selfTarget {
                await checkNow(targets: [target.id])
            }
        } catch {
            report(error, doing: String(localized: "Couldn't add Youpdated's entry."))
        }
    }

    public func declineSelfWatch() async {
        declinedSelfWatch = true
        await update(SettingsPatch(selfWatchDeclined: true))
    }

    public func dismissCLINotice() async {
        showsCLINotice = false
        await update(SettingsPatch(cliNoticeShown: true))
    }

    public func dismissFirstRun() {
        isFirstRun = false
    }

    /// The config changed on disk (`youpdated add` from terminal)
    public func configChanged() async {
        guard engine != nil, status?.locked != true else { return }
        await refreshStatus()
        await sources.reload()
        await loadPrivacy()
        await loadNotify()
    }

    /// The engine reads and writes the config's privacy options
    public var canEditPrivacy: Bool { hello?.ops.contains("privacy.set") == true }

    public func loadPrivacy() async {
        guard let engine, canEditPrivacy, !needsPassphrase, status?.locked != true else { return }
        do {
            privacy = try await engine.privacy()
        } catch {
            privacy = nil
        }
    }

    public enum PrivacyOutcome: Equatable, Sendable {
        case saved
        /// The change leaves `user_agent: youpdated` on an encrypted, proxied setup
        case needsUserAgentConfirmation
        case failed(String)
    }

    /// Changes the config
    public func setPrivacy(
        proxy: String?? = nil, fastMode: Bool? = nil, confirmUserAgent: Bool = false
    ) async -> PrivacyOutcome {
        guard let engine else { return .failed(String(localized: "Youpdated's engine isn't running.")) }
        do {
            privacy = try await engine.setPrivacy(proxy: proxy, fastMode: fastMode, confirmUserAgent: confirmUserAgent)
        } catch let error as EngineError where error.code == .userAgentUnconfirmed {
            return .needsUserAgentConfirmation
        } catch {
            return .failed(SourcesModel.message(for: error))
        }
        if confirmUserAgent || needsUserAgentConfirmation {
            await refreshStatus()
        }
        return .saved
    }

    /// The user agreed to send requests as Youpdated
    public func confirmUserAgent() async {
        guard let engine else { return }
        do {
            privacy = try await engine.setPrivacy(confirmUserAgent: true)
        } catch {
            report(error, doing: String(localized: "Couldn't save that Youpdated may identify itself."))
            return
        }
        await refreshStatus()
        await tick()
    }

    public var canEditNotify: Bool { hello?.ops.contains("notify.set") == true }

    public func loadNotify() async {
        guard let engine, canEditNotify, !needsPassphrase, status?.locked != true else { return }
        do {
            notify = try await engine.notify()
        } catch {
            notify = nil
        }
    }

    /// Replaces every webhook in the config
    public func saveWebhooks(_ webhooks: [Webhook]) async -> String? {
        await editNotify { try await $0.setNotify(webhooks: webhooks) }
    }

    public func saveCommand(_ command: NotifyCommand?) async -> String? {
        await editNotify { try await $0.setNotify(command: .some(command)) }
    }

    private func editNotify(_ edit: (Engine) async throws -> Notify) async -> String? {
        guard let engine else { return String(localized: "Youpdated's engine isn't running.") }
        do {
            notify = try await edit(engine)
            return nil
        } catch {
            return SourcesModel.message(for: error)
        }
    }

    /// Sends an example update
    public func testWebhook(_ webhook: Webhook) async -> String? {
        await testNotify { try await $0.testNotify(webhook: webhook) }
    }

    public func testCommand(_ command: NotifyCommand) async -> String? {
        await testNotify { try await $0.testNotify(command: command) }
    }

    private func testNotify(_ send: (Engine) async throws -> Void) async -> String? {
        guard let engine else { return String(localized: "Youpdated's engine isn't running.") }
        do {
            try await send(engine)
            return nil
        } catch let error as EngineError where error.code == .userAgentUnconfirmed {
            await refreshStatus()
            return error.message
        } catch {
            return SourcesModel.message(for: error)
        }
    }

    public enum NotificationAction: String, Sendable {
        case open, markRead, snooze
    }

    /// A notification's button, or a (`open`) click
    @discardableResult
    public func respond(_ action: NotificationAction, itemIds: [String], url: URL?) async -> Date? {
        switch action {
        case .open:
            if let url { platform.open(url) }
            await inbox.mark(true, ids: itemIds)
        case .markRead:
            await inbox.mark(true, ids: itemIds)
        case .snooze:
            guard let engine else { return nil }
            do {
                return try await engine.snooze(ids: itemIds, minutes: 60).until
            } catch {
                report(error, doing: String(localized: "Couldn't snooze."))
            }
        }
        return nil
    }

    public func snooze(_ ids: [String], minutes: Int = 60) async {
        guard let engine, !ids.isEmpty else { return }
        do {
            let until = try await engine.snooze(ids: ids, minutes: minutes).until
            let items = inbox.items.filter { ids.contains($0.id) }
            guard let first = items.first else { return }
            let alert = Alert(priority: .high, target: first.targetRef, itemIds: items.map(\.id))
            platform.schedule(notifications([alert], items: items), at: until)
        } catch {
            report(error, doing: String(localized: "Couldn't snooze."))
        }
    }

    /// The target of a source problem, for Retry
    public func target(for problem: Problem) -> TargetKey? {
        guard problem.kind == .source else { return nil }
        if let key = problem.key { return TargetKey(source: problem.source, key: key) }
        // an engine from before `Problem.key`
        return sources.targets.first { $0.source == problem.source && $0.display == problem.target }?.id
    }

    /// Retry in the Problems popover: checks just that target
    public func retry(_ problem: Problem) async {
        guard let key = target(for: problem) else { return }
        problems.removeAll { $0 == problem }
        await checkNow(targets: [key])
        // Without a connection it wasn't retried
        if connection != .online { problems = (problems + [problem]).uniqued() }
    }

    public var problemReport: String {
        var failure: String?
        if case .failed(let message) = engineState { failure = message }
        return ProblemReport.text(
            problems: problems, appProblems: appProblems, configError: status?.configError, engineFailure: failure)
    }

    /// Nothing followed (not including Youpdated): the window shows the big Add field
    public var isEmptySetup: Bool {
        sources.loaded && sources.targets.allSatisfy(\.starred) && sources.pending.isEmpty
    }

    func report(_ error: Error, doing: String) {
        if let error = error as? EngineError {
            switch error.code {
            case .locked:
                needsPassphrase = true
                return
            case .staleKey:
                forgetKey()
                needsPassphrase = true
                return
            case .historyBusy:
                return
            default:
                break
            }
        }
        if error is CancellationError || !isRunning { return }
        Self.log.error("\(doing, privacy: .public) \(String(describing: error), privacy: .public)")
        AppLog.shared.write("\(doing) \(String(describing: error))")
        appProblems.append(AppProblem(title: doing, detail: SourcesModel.message(for: error), date: now()))
    }

    public func clearAppProblems() {
        appProblems.removeAll()
    }

    /// For the widget, after a check and whenever what's unread changes
    func writeSnapshot() async {
        guard isDefault, let url = platform.snapshotURL, let engine else { return }
        if (try? await engine.writeSnapshot(to: url.path)) != nil {
            platform.snapshotWritten()
        }
    }
}

extension EngineState {
    var failed: Bool {
        if case .failed = self { return true }
        return false
    }
}

extension Array where Element: Hashable {
    func uniqued() -> [Element] {
        var seen = Set<Element>()
        return filter { seen.insert($0).inserted }
    }
}
