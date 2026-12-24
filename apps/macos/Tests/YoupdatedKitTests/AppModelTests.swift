import Foundation
import Testing
@testable import YoupdatedKit

@MainActor
@Suite struct AppModelTests {
    @Test func launchLoadsEverything() async throws {
        let harness = Harness()
        await harness.model.launch()
        let model = harness.model
        #expect(model.engineState == .ready)
        #expect(harness.engine.ops == ["hello", "status", "settings.get", "privacy.get", "notify.get", "problems.list", "inbox.list", "upcoming.list", "targets.list", "pending.list"])
        #expect(model.engineVersion == "1.0.0")
        #expect(model.inbox.items.count == 6)
        #expect(model.inbox.upcoming.map(\.display) == ["Some Channel", "NASA"])
        #expect(model.unread == 4)
        #expect(model.sources.targets.first?.starred == true)
        #expect(model.problems.count == 2)
        #expect(model.menuBarState == .problems)
        #expect(model.appUpdate?.version == "1.1.0")
        #expect(model.recentUnread().map(\.target.display).first == "Void1-1/youpdated")
        // last run 08:00:06 by the app, every 6 hours: nothing due when launched
        #expect(model.nextCheck == ContractCoding.parseTimestamp("2026-10-29T14:00:06Z"))
    }

    @Test func refusesAnotherContract() async {
        let harness = Harness { $0.answer("hello", reply: [
            "ok": true, "engine": "2.0.0", "contract": 2, "ops": [], "commit": NSNull(), "encryption": true,
        ]) }
        await harness.model.launch()
        guard case .failed(let message) = harness.model.engineState else {
            Issue.record("expected the engine to be refused")
            return
        }
        #expect(message.contains("contract 2"))
        #expect(harness.engine.ops == ["hello", "shutdown"])
        #expect(harness.model.menuBarState == .problems)
    }

    @Test func firstLaunchCreatesTheConfigAndChecks() async {
        let harness = Harness {
            $0.script("status", "status/first_launch")
            $0.answer("status", reply: statusReply(["last_run": NSNull(), "last_run_by": NSNull(), "counts": NSNull()]))
        }
        await harness.model.launch()
        let ops = harness.engine.ops
        #expect(ops.prefix(3) == ["hello", "status", "config.init"])
        #expect(harness.model.isFirstRun)
        #expect(harness.engine.requests("config.init").first?["self_watch"] as? Bool == true)
        #expect(ops.contains("check"))
    }

    @Test func lockedAsksForThePassphrase() async {
        let harness = Harness { $0.script("status", "status/locked") }
        await harness.model.launch()
        #expect(harness.model.needsPassphrase)
        #expect(harness.model.menuBarState == .locked)
        #expect(harness.engine.ops == ["hello", "status"])
    }

    @Test func wrongPassphraseSaysSo() async {
        let harness = Harness {
            $0.script("status", "status/locked")
            $0.script("unlock", "unlock/wrong_passphrase")
        }
        await harness.model.launch()
        let unlocked = await harness.model.unlock("wrong", remember: true)
        #expect(!unlocked)
        #expect(harness.model.needsPassphrase)
        #expect(harness.model.passphraseError != nil)
        #expect(harness.platform.key == nil)
    }

    @Test func rememberedKeyUnlocksAtLaunch() async {
        let harness = Harness { $0.script("status", "status/locked", "status/ok") }
        harness.platform.key = Self.key
        await harness.model.launch()
        #expect(!harness.model.needsPassphrase)
        let unlock = harness.engine.requests("unlock").first
        #expect(unlock?["key"] as? String == Self.key && unlock?["passphrase"] == nil)
        #expect(harness.engine.ops.contains("inbox.list"))
    }

    @Test func staleRememberedKeyIsForgottenAndRememberIsOffered() async {
        let harness = Harness {
            $0.script("status", "status/locked")
            $0.script("unlock", "unlock/stale_key")
        }
        harness.platform.key = Self.key
        await harness.model.launch()
        #expect(harness.model.needsPassphrase)
        #expect(harness.platform.key == nil)
        #expect(harness.model.passphraseError == nil)
        #expect(harness.model.remembersByDefault)
    }

    @Test func unlockingWithThePassphraseRemembersTheKeyOnlyWhenAsked() async {
        let harness = Harness { $0.script("status", "status/locked", "status/ok") }
        await harness.model.launch()
        #expect(await harness.model.unlock("correct horse", remember: false))
        #expect(harness.platform.key == nil)
        #expect(harness.engine.ops.contains("key.get"))
        #expect(!harness.model.needsPassphrase)
        #expect(harness.model.inbox.loaded)

        harness.model.setRemembered(true)
        #expect(harness.platform.key == Self.key)
    }

    @Test func lockedMeansThePromptIsUpOrTheEngineIsLocked() async {
        let harness = Harness { $0.script("status", "status/locked") }
        await harness.model.launch()
        #expect(harness.model.isLocked)
        #expect(await harness.model.unlock("correct horse", remember: false))
        #expect(!harness.model.isLocked)
    }

    @Test func encryptingFromSettingsRemembersTheKeyWhenAsked() async {
        let harness = Harness()
        await harness.model.launch()
        #expect(harness.model.supportsEncryption)
        #expect(harness.model.canEncrypt)
        #expect(!harness.model.needsEncryptionExtra)
        #expect(await harness.model.encrypt(passphrase: "correct horse", remember: true) == .done)
        #expect(harness.engine.requests("encryption.enable").first?["passphrase"] as? String == "correct horse")
        #expect(harness.platform.key == Self.key)

        #expect(await harness.model.encrypt(passphrase: "correct horse", remember: false) == .done)
        #expect(harness.platform.key == nil)
    }

    @Test func anEngineWithoutCryptographyOffersTheExtraInstead() async {
        var hello = Fixtures.named("hello/ok").reply
        hello["encryption"] = false
        let harness = Harness { $0.answer("hello", reply: hello) }
        await harness.model.launch()
        #expect(harness.model.supportsEncryption)
        #expect(!harness.model.canEncrypt)
        #expect(harness.model.needsEncryptionExtra)

        let encrypted = Harness {
            $0.answer("hello", reply: hello)
            $0.script("status", "status/locked")
        }
        await encrypted.model.launch()
        #expect(!encrypted.model.needsEncryptionExtra)
    }

    @Test func changingThePassphraseReplacesOnlyARememberedKey() async {
        let harness = Harness()
        await harness.model.launch()
        harness.platform.key = "an old key"
        #expect(await harness.model.changePassphrase(current: "correct horse", new: "battery staple") == .done)
        let request = harness.engine.requests("encryption.change").first
        #expect(request?["passphrase"] as? String == "correct horse")
        #expect(request?["new_passphrase"] as? String == "battery staple")
        #expect(harness.platform.key == Self.key)

        harness.platform.key = nil
        #expect(await harness.model.changePassphrase(current: "battery staple", new: "another") == .done)
        #expect(harness.platform.key == nil)
    }

    @Test func aWrongCurrentPassphraseChangesNothing() async {
        let harness = Harness { $0.script("encryption.change", "encryption.change/wrong_passphrase") }
        await harness.model.launch()
        harness.platform.key = "an old key"
        #expect(await harness.model.changePassphrase(current: "wrong", new: "battery staple") == .wrongPassphrase)
        #expect(harness.platform.key == "an old key")
        #expect(!harness.model.needsPassphrase)
    }

    @Test func turningEncryptionOffForgetsTheKey() async {
        let harness = Harness()
        await harness.model.launch()
        harness.platform.key = Self.key
        #expect(await harness.model.decrypt(passphrase: "correct horse") == .done)
        #expect(harness.platform.key == nil)
    }

    @Test func encryptionWaitsForARunningCheck() async {
        let harness = Harness { $0.script("encryption.disable", "encryption.disable/busy") }
        await harness.model.launch()
        harness.platform.key = Self.key
        guard case .failed(let message) = await harness.model.decrypt(passphrase: "correct horse") else {
            Issue.record("expected a failure")
            return
        }
        #expect(message.contains("check is running"))
        #expect(harness.platform.key == Self.key)
    }

    @Test func aRestartedEngineUnlocksWithTheKeyInMemory() async {
        let harness = Harness { $0.script("status", "status/locked", "status/ok", "status/locked", "status/ok") }
        await harness.model.launch()
        #expect(await harness.model.unlock("correct horse", remember: false))

        await harness.model.engineReady()
        #expect(!harness.model.needsPassphrase)
        #expect(harness.engine.requests("unlock").last?["key"] as? String == Self.key)
    }

    @Test func aStaleKeyFromAnyOpAsksForThePassphrase() async {
        let harness = encryptedHarness()
        await harness.model.launch()
        harness.engine.script("check", "_errors/stale_key")
        await harness.model.checkNow()
        #expect(harness.model.needsPassphrase)
        #expect(harness.platform.key == nil)
        #expect(harness.model.remembersByDefault)
    }

    static let key = "3q2+7wABAgMEBQYHCAkKCwwNDg8QERITFBUWFxgZGhs="

    /// Encrypted, and unlocked with the remembered key at launch
    private func encryptedHarness() -> Harness {
        let harness = Harness {
            $0.script("status", "status/locked")
            $0.answer("status", reply: statusReply(["encrypted": ["config": true, "history": true]]))
        }
        harness.platform.key = Self.key
        return harness
    }

    @Test func lockHidesEverythingAndHasTheEngineForget() async {
        let harness = encryptedHarness()
        await harness.model.launch()
        #expect(harness.model.canLock)
        #expect(!harness.model.inbox.items.isEmpty)
        #expect(!harness.model.sources.targets.isEmpty)

        harness.engine.script("status", "status/locked")
        await harness.model.lock()

        #expect(harness.engine.ops.last(where: { $0 != "status" }) == "lock")
        #expect(harness.model.needsPassphrase)
        #expect(harness.model.menuBarState == .locked)
        #expect(!harness.model.canLock)
        #expect(harness.model.inbox.items.isEmpty && !harness.model.inbox.loaded)
        #expect(harness.model.sources.targets.isEmpty)
        #expect(harness.model.notify == nil && harness.model.privacy == nil)
        #expect(harness.platform.key == Self.key)
    }

    @Test func aRestartedEngineAfterLockAsksForThePassphrase() async {
        let harness = encryptedHarness()
        await harness.model.launch()
        harness.engine.script("status", "status/locked", "status/locked")
        await harness.model.lock()

        await harness.model.engineReady()
        #expect(harness.model.needsPassphrase)
        #expect(harness.engine.requests("unlock").count == 1)
    }

    @Test func theRememberedKeyUnlocksAfterAuthenticating() async {
        let harness = encryptedHarness()
        await harness.model.launch()
        harness.engine.script("status", "status/locked")
        await harness.model.lock()
        #expect(harness.model.canUnlockWithStoredKey)

        harness.platform.authenticates = false
        #expect(!(await harness.model.unlockWithStoredKey()))
        #expect(harness.model.needsPassphrase)
        #expect(harness.engine.requests("unlock").count == 1)

        harness.platform.authenticates = true
        #expect(await harness.model.unlockWithStoredKey())
        #expect(harness.platform.authenticationReasons.count == 2)
        #expect(harness.engine.requests("unlock").last?["key"] as? String == Self.key)
        #expect(!harness.model.needsPassphrase && !harness.model.lockedByUser)
        #expect(harness.model.inbox.loaded)
    }

    @Test func aCheckThatEndsAfterLockShowsNothing() async {
        let harness = encryptedHarness()
        await harness.model.launch()
        let posted = harness.platform.posted.count
        let checks = harness.engine.requests("check").count
        harness.engine.hold("check")
        let check = Task { await harness.model.checkNow() }
        while harness.engine.requests("check").count == checks { await Task.yield() }

        harness.engine.script("status", "status/locked")
        await harness.model.lock()
        harness.engine.release("check")
        await check.value

        #expect(harness.model.inbox.items.isEmpty)
        #expect(harness.platform.posted.count == posted)
        #expect(harness.model.problems.isEmpty)
    }

    @Test func lockIsOfferedOnlyWhenEncrypted() async {
        let harness = Harness()
        await harness.model.launch()
        #expect(!harness.model.offersLock && !harness.model.canLock)
        await harness.model.lock()
        #expect(!harness.engine.ops.contains("lock"))
        #expect(!harness.model.needsPassphrase)
    }

    @Test func autoLockDefaultsToThreeDaysUnused() async {
        let harness = encryptedHarness()
        #expect(harness.model.autoLock == AutoLock(onScreenLock: false, idleMinutes: 3 * 24 * 60))
        await harness.model.launch()

        harness.platform.idle = 3 * 86400 - 60
        await harness.model.lookForIdle()
        #expect(!harness.model.isLocked)

        harness.engine.script("status", "status/locked")
        harness.clock.advance(60)
        harness.platform.idle = 3 * 86400
        await harness.model.lookForIdle()
        #expect(harness.model.needsPassphrase && harness.model.lockedByUser)
        #expect(harness.engine.ops.contains("lock"))
    }

    @Test func neverLocksWhenUnused() async {
        let harness = encryptedHarness()
        harness.model.autoLock.idleMinutes = 0
        await harness.model.launch()
        harness.platform.idle = 30 * 86400
        await harness.model.lookForIdle()
        harness.model.willSleep()
        harness.clock.advance(30 * 86400)
        await harness.model.didWake()
        #expect(!harness.model.isLocked)
        #expect(AppDefaults(harness.scratch.defaults).autoLock.idleMinutes == 0)
    }

    @Test func timeAsleepCountsAsUnused() async {
        let harness = encryptedHarness()
        harness.model.autoLock.idleMinutes = 60
        await harness.model.launch()
        harness.platform.idle = 50 * 60
        harness.model.willSleep()
        harness.clock.advance(20 * 60)
        harness.platform.idle = 0
        harness.engine.script("status", "status/locked")
        await harness.model.didWake()
        #expect(harness.model.needsPassphrase)
    }

    @Test func aShortSleepDoesntLock() async {
        let harness = encryptedHarness()
        harness.model.autoLock.idleMinutes = 60
        await harness.model.launch()
        harness.platform.idle = 10 * 60
        harness.model.willSleep()
        harness.clock.advance(20 * 60)
        await harness.model.didWake()
        #expect(!harness.model.isLocked)
    }

    @Test func lockingWithTheScreenIsOptIn() async {
        let harness = encryptedHarness()
        await harness.model.launch()
        await harness.model.screenLocked()
        #expect(!harness.model.isLocked)

        harness.model.autoLock.onScreenLock = true
        harness.engine.script("status", "status/locked")
        await harness.model.screenLocked()
        #expect(harness.model.needsPassphrase)
        #expect(AppDefaults(harness.scratch.defaults).autoLock.onScreenLock)
    }

    @Test func autoLockNeedsEncryption() async {
        let harness = Harness()
        harness.model.autoLock.onScreenLock = true
        await harness.model.launch()
        harness.platform.idle = 30 * 86400
        await harness.model.lookForIdle()
        await harness.model.screenLocked()
        #expect(!harness.engine.ops.contains("lock") && !harness.model.isLocked)
    }

    @Test func checkPostsAlertsAndRecordsProblems() async {
        let harness = Harness()
        await harness.model.launch()
        await harness.model.checkNow()
        #expect(harness.platform.posted.map(\.title) == ["python/cpython", "Youpdated 1.1.0 is available", "Team Fortress 2"])
        #expect(harness.model.problems.map(\.kind) == [.source, .notify])
        #expect(harness.model.lastCheck == ContractCoding.parseTimestamp("2026-10-29T08:00:06Z"))
        #expect(!harness.model.isChecking)
        #expect(Array(harness.engine.ops.suffix(5)) == ["status", "check", "inbox.list", "upcoming.list", "targets.list"])
    }

    @Test func historyHeldByTheCLIRetriesLater() async {
        let harness = Harness { $0.script("check", "check/history_busy") }
        await harness.model.launch()
        await harness.model.checkNow()
        #expect(harness.model.appProblems.isEmpty)
        #expect(harness.model.secondsUntilNextTick() <= 300)
        harness.clock.advance(301)
        await harness.model.tick()
        #expect(harness.engine.requests("check").count == 2)
    }

    @Test func busyIsNotAProblem() async {
        let harness = Harness { $0.script("check", "check/busy") }
        await harness.model.launch()
        await harness.model.checkNow()
        #expect(harness.model.appProblems.isEmpty)
    }

    @Test func cliRunsShowTheNoticeOnce() async {
        let harness = Harness { $0.answer("status", with: "status/cli_ran") }
        await harness.model.launch()
        #expect(harness.model.showsCLINotice)
        await harness.model.dismissCLINotice()
        #expect(!harness.model.showsCLINotice)
        #expect(harness.engine.requests("settings.set").last?["settings"] as? [String: Bool] == ["cli_notice_shown": true])
    }

    @Test func anotherClientsCheckIsNotTheCLI() async {
        let harness = Harness { $0.answer("status", with: "status/other_client") }
        await harness.model.launch()
        #expect(!harness.model.showsCLINotice)
    }

    @Test func pauseAndResume() async {
        let harness = Harness()
        await harness.model.launch()
        harness.model.pause(.untilResumed)
        #expect(harness.model.menuBarState == .paused)
        #expect(harness.defaults.pause == .indefinitely)
        harness.clock.advance(86400)
        await harness.model.tick()
        #expect(harness.engine.requests("check").isEmpty)
        await harness.model.resume()
        #expect(harness.engine.requests("check").count == 1)
    }

    @Test func wakeChecksWhenDue() async {
        let harness = Harness()
        await harness.model.launch()
        await harness.model.didWake()
        #expect(harness.engine.requests("check").isEmpty)
        harness.clock.advance(6 * 3600)
        await harness.model.didWake()
        #expect(harness.engine.requests("check").count == 1)
    }

    @Test func digestGoesOutAtItsTimeAndAfterWake() async {
        let harness = Harness()
        await harness.model.launch()
        await harness.model.update(SettingsPatch(digestTime: .some("18:00")))
        #expect(harness.engine.requests("settings.set").last?["settings"] as? [String: String] == ["digest_time": "18:00"])
        // the fixture's reply turns it on
        #expect(harness.model.settings.digestTime == "18:00")
        await harness.model.tick()
        #expect(harness.engine.requests("digest.send").isEmpty)
        harness.clock.set("2026-10-30T07:00:00Z")
        await harness.model.didWake()
        #expect(harness.engine.requests("digest.send").count == 1)
        #expect(harness.platform.posted.last?.title == "Team Fortress 2")
    }

    @Test func privacyIsReadAtLaunchAndAProxyThatFailsIsExplained() async {
        let harness = Harness()
        await harness.model.launch()
        #expect(harness.model.privacy?.proxy == nil)
        harness.engine.script("privacy.set", "privacy.set/unreachable", "privacy.set/tor")
        guard case .failed(let problem) = await harness.model.setPrivacy(proxy: "socks5://127.0.0.1:9050") else {
            Issue.record("expected a failure")
            return
        }
        #expect(problem.contains("cannot reach the proxy"))
        #expect(harness.model.privacy?.proxy == nil)
        #expect(harness.model.appProblems.isEmpty)
        #expect(await harness.model.setPrivacy(proxy: "socks5://127.0.0.1:9050") == .saved)
        #expect(harness.model.privacy?.proxy == "socks5://127.0.0.1:9050")
        #expect(harness.engine.requests("privacy.set").last?["proxy"] as? String == "socks5://127.0.0.1:9050")
    }

    @Test func anUnconfirmedUserAgentWaitsForTheUser() async {
        let harness = Harness {
            $0.script("status", "status/named_user_agent")
            $0.script("privacy.set", "privacy.set/confirm_user_agent")
        }
        harness.clock.advance(6 * 3600)
        await harness.model.launch()
        // a check is due, but nothing is sent and it isn't an error
        #expect(harness.model.needsUserAgentConfirmation)
        #expect(harness.engine.requests("check").isEmpty)
        #expect(harness.model.appProblems.isEmpty)

        await harness.model.confirmUserAgent()
        #expect(harness.engine.requests("privacy.set").last?["confirm_user_agent"] as? Bool == true)
        #expect(!harness.model.needsUserAgentConfirmation)
        #expect(harness.engine.requests("check").count == 1)
    }

    @Test func aRefusedCheckAsksInsteadOfReportingAProblem() async {
        let harness = Harness {
            $0.script("check", "check/user_agent_unconfirmed")
            $0.script("status", "status/ok", "status/ok", "status/named_user_agent")
        }
        await harness.model.launch()
        await harness.model.checkNow()
        #expect(harness.model.needsUserAgentConfirmation)
        #expect(harness.model.appProblems.isEmpty)
    }

    @Test func aProxyThatNeedsTheUserAgentConfirmedAsksFirst() async {
        let harness = Harness {
            $0.script("privacy.set", "privacy.set/user_agent_unconfirmed", "privacy.set/confirm_user_agent")
        }
        await harness.model.launch()
        #expect(await harness.model.setPrivacy(proxy: "socks5://127.0.0.1:9050") == .needsUserAgentConfirmation)
        #expect(harness.model.privacy?.proxy == nil)
        #expect(await harness.model.setPrivacy(proxy: "socks5://127.0.0.1:9050", confirmUserAgent: true) == .saved)
        let sent = harness.engine.requests("privacy.set").last
        #expect(sent?["proxy"] as? String == "socks5://127.0.0.1:9050")
        #expect(sent?["confirm_user_agent"] as? Bool == true)
        #expect(harness.model.appProblems.isEmpty)
    }

    @Test func webhooksAreReadForSettingsAndSavedOrExplained() async {
        let harness = Harness {
            $0.script("notify.set", "notify.set/webhooks", "notify.set/bad_url", "notify.set/remove_command")
            $0.script("notify.test", "notify.test/webhook", "notify.test/command_failed")
        }
        await harness.model.launch()
        // at launch
        #expect(harness.model.notify?.webhooks.map(\.format) == [nil, "discord"])
        #expect(harness.model.notify?.webhooks.map(\.sendsAs) == ["ntfy", "discord"])

        let hooks = [
            Webhook(url: "https://ntfy.sh/my-private-topic"),
            Webhook(url: "https://example.com/hook", format: "json",
                    headers: [Header(name: "Authorization", value: "Bearer abc123")], priority: .high, digest: false),
        ]
        #expect(await harness.model.saveWebhooks(hooks) == nil)
        #expect(harness.model.notify?.webhooks.last?.headers == [Header(name: "Authorization", value: "Bearer abc123")])
        let sent = harness.engine.requests("notify.set").last
        #expect(sent?["command"] == nil)
        #expect((sent?["webhooks"] as? [[String: Any]])?.first?["format"] == nil)

        let refused = await harness.model.saveWebhooks([Webhook(url: "ntfy.sh/topic")])
        #expect(refused?.contains("http(s)") == true)
        #expect(harness.model.notify?.webhooks.count == 2)

        #expect(await harness.model.saveCommand(nil) == nil)
        #expect(harness.engine.requests("notify.set").last?["command"] is NSNull)
        #expect(harness.model.notify?.command == nil)

        #expect(await harness.model.testWebhook(hooks[0]) == nil)
        let failed = await harness.model.testCommand(NotifyCommand(run: #"notify-send "{label}" "{title}""#))
        #expect(failed?.contains("exit 1") == true)
        #expect(harness.model.appProblems.isEmpty)
    }

    @Test func selfWatchOffer() async {
        let harness = Harness()
        harness.engine.answer("status", reply: statusReply(["self_watch": "absent"]))
        harness.engine.answer("targets.list", reply: ["ok": true, "targets": []])
        await harness.model.launch()
        #expect(harness.model.offersSelfWatch)
        await harness.model.declineSelfWatch()
        #expect(!harness.model.offersSelfWatch)
        #expect(harness.engine.requests("settings.set").last?["settings"] as? [String: Bool] == ["self_watch_declined": true])
    }

    @Test func hidingSelfWatchSuggestionsHidesTheOfferAndIsRemembered() async {
        let harness = Harness()
        harness.engine.answer("status", reply: statusReply(["self_watch": "absent"]))
        harness.engine.answer("targets.list", reply: ["ok": true, "targets": []])
        await harness.model.launch()
        #expect(harness.model.offersSelfWatch)
        harness.model.hidesSelfWatchSuggestions = true
        #expect(!harness.model.offersSelfWatch)
        #expect(harness.model.defaults.hidesSelfWatchSuggestions)
        // nothing is declined for the CLI or the other app
        #expect(harness.engine.requests("settings.set").isEmpty)
        harness.model.hidesSelfWatchSuggestions = false
        #expect(harness.model.offersSelfWatch)
    }

    @Test func deletingACardsUpdatesRemovesThemForGood() async {
        let harness = Harness()
        await harness.model.launch()
        #expect(harness.model.inbox.canDelete)
        let before = harness.model.inbox.items.count
        await harness.model.inbox.delete(ids: ["i_8f3a1c2e9b7d4a10"])
        #expect(harness.model.inbox.items.count == before - 1)
        #expect(!harness.model.inbox.items.contains { $0.id == "i_8f3a1c2e9b7d4a10" })
        #expect(harness.engine.requests("inbox.delete").last?["ids"] as? [String] == ["i_8f3a1c2e9b7d4a10"])
        #expect(harness.model.unread == 3)
        #expect(harness.platform.withdrawn == ["i_8f3a1c2e9b7d4a10"])
    }

    @Test func notificationButtons() async throws {
        let harness = Harness()
        await harness.model.launch()
        let url = URL(string: "https://example.com/x")!
        await harness.model.respond(.open, itemIds: ["i_8f3a1c2e9b7d4a10"], url: url)
        #expect(harness.platform.opened == [url])
        #expect(harness.engine.requests("inbox.mark").last?["ids"] as? [String] == ["i_8f3a1c2e9b7d4a10"])
        #expect(harness.model.inbox.items.first { $0.id == "i_8f3a1c2e9b7d4a10" }?.read == true)
        #expect(harness.platform.withdrawn == ["i_8f3a1c2e9b7d4a10"])
        let until = await harness.model.respond(.snooze, itemIds: ["i_2b9e5d7f0c1a3e44"], url: nil)
        #expect(until == ContractCoding.parseTimestamp("2026-10-29T09:05:00Z"))
        #expect(harness.engine.requests("inbox.snooze").last?["minutes"] as? Int == 60)
    }

    @Test func crashIsAProblemAndTheEngineRestarts() async throws {
        let first = FakeEngine()
        let second = FakeEngine()
        let engines = EngineQueue([first, second])
        let platform = FakePlatform()
        let scratch = ScratchDefaults()
        defer { withExtendedLifetime(scratch) {} }
        let model = AppModel(
            launch: { try engines.next() }, platform: platform,
            defaults: AppDefaults(scratch.defaults),
            appVersion: "1.0.0", now: { ContractCoding.parseTimestamp("2026-10-29T08:00:06Z")! },
            sleep: { _ in await Task.yield() })
        await model.launch()
        first.crash(stderr: "Traceback\nRuntimeError: boom")
        for _ in 0..<200 where second.ops.count < 6 {
            try await Task.sleep(for: .milliseconds(10))
        }
        #expect(model.appProblems.count == 1)
        #expect(model.appProblems.first?.detail.contains("boom") == true)
        #expect(second.ops.prefix(2) == ["hello", "status"])
        #expect(model.engineState == .ready)
    }

    @Test func quitSendsShutdown() async {
        let harness = Harness()
        await harness.model.launch()
        await harness.model.quit()
        #expect(harness.engine.ops.last == "shutdown")
    }
}

@MainActor
@Suite struct SourcesFlowTests {
    @Test func pasteThenPreviewThenAddThenCheck() async throws {
        let harness = Harness()
        await harness.model.launch()
        let sources = harness.model.sources
        await sources.preview("  https://github.com/python/cpython ")
        guard case .ready(let value, let preview) = sources.add else {
            Issue.record("expected a preview, got \(sources.add)")
            return
        }
        #expect(value == "https://github.com/python/cpython")
        #expect(preview.newest?.title == "v3.14.7")
        await sources.confirmAdd()
        #expect(sources.add == .added([TargetRef(source: "git", key: "github.com/python/cpython", display: "python/cpython")]))
        let add = try #require(harness.engine.requests("targets.add").first)
        #expect(add["source"] as? String == "git")
        #expect(add["entries"] as? [String] == ["python/cpython"])
        // not sent without one
        #expect(add["installed"] == nil)
        // the new target is checked at once, so its newest item shows
        let check = try #require(harness.engine.requests("check").last)
        #expect(check["targets"] as? [[String: String]] == [["source": "git", "key": "github.com/python/cpython"]])
    }

    @Test func ambiguousAsksWhichSource() async throws {
        let harness = Harness { $0.script("targets.preview", "targets.preview/ambiguous", "targets.preview/picked") }
        await harness.model.launch()
        let sources = harness.model.sources
        await sources.preview("express")
        #expect(sources.add == .choosing("express", choices: ["homebrew", "npm", "pypi"]))
        await sources.choose(source: "npm")
        guard case .ready(_, let preview) = sources.add else {
            Issue.record("expected a preview")
            return
        }
        #expect(preview.alreadyWatching)
        #expect(harness.engine.requests("targets.preview").last?["source"] as? String == "npm")
    }

    @Test func unrecognizedFails() async {
        let harness = Harness { $0.script("targets.preview", "targets.preview/unrecognized") }
        await harness.model.launch()
        await harness.model.sources.preview("hello there")
        guard case .failed(_, let message) = harness.model.sources.add else {
            Issue.record("expected a failure")
            return
        }
        #expect(message.contains("could not be determined"))
    }

    @Test func removeCanForgetHistory() async throws {
        let harness = Harness()
        await harness.model.launch()
        let target = try #require(harness.model.sources.targets.first { $0.source == "steam" })
        await harness.model.sources.remove(target, wipe: true)
        let remove = try #require(harness.engine.requests("targets.remove").first)
        #expect(remove["wipe"] as? Bool == true)
        #expect(remove["key"] as? String == "440")
        await harness.model.sources.remove(target, wipe: false)
        #expect(harness.engine.requests("targets.remove").last?["wipe"] == nil)
    }

    @Test func importPreviewThenApply() async throws {
        let harness = Harness { $0.answer("import.preview", with: "import.preview/path") }
        await harness.model.launch()
        let sources = harness.model.sources
        await sources.previewImport(.path("/Users/me/project/package.json"))
        guard case .ready(_, let preview) = sources.importing else {
            Issue.record("expected an import preview")
            return
        }
        #expect(preview.count == 2)
        #expect(preview.skipped.first?.what == "my-lib")
        await sources.confirmImport()
        #expect(sources.importing == .done(ImportApplyReply.Summary(added: 2, skipped: 1)))
        let check = try #require(harness.engine.requests("check").last)
        #expect((check["targets"] as? [[String: String]])?.count == 2)
    }

    @Test func whatANewConfigFollowsDoesntDependOnThisOne() async throws {
        let harness = Harness { $0.answer("targets.preview", with: "targets.preview/picked") }
        await harness.model.launch()
        let add = harness.model.add
        await harness.model.sources.preview("express", source: "npm")
        #expect(add.alreadyWatching && !add.canFollow)
        add.isForNewConfig = true
        #expect(!add.alreadyWatching && add.canFollow)
        add.reset()
        #expect(!add.isForNewConfig)
    }

    @Test func followingInAConfigThatWasJustMade() async throws {
        let harness = Harness()
        await harness.model.launch()
        let link = "https://github.com/python/cpython"
        #expect(await harness.model.add.follow(link, source: "git", priority: .high, installed: ""))
        #expect(harness.engine.requests("targets.preview").last?["source"] as? String == "git")
        #expect(harness.engine.requests("targets.add").count == 1)
        #expect(harness.engine.requests("priority.set").last?["priority"] as? String == "high")
        #expect(harness.model.add.flow == .idle && harness.model.add.text.isEmpty)
    }

    @Test func aFollowThatNeedsAnAnswerKeepsWhatWasTyped() async {
        let harness = Harness { $0.answer("targets.preview", with: "targets.preview/ambiguous") }
        await harness.model.launch()
        #expect(await !harness.model.add.follow("express", source: nil, priority: .high, installed: ""))
        #expect(harness.model.add.text == "express" && harness.model.add.priority == .high)
        #expect(harness.model.add.choices == ["homebrew", "npm", "pypi"])
        #expect(harness.engine.requests("targets.add").isEmpty)
    }

    @Test func importingEverythingAtOnce() async {
        let harness = Harness { $0.answer("import.preview", with: "import.preview/path") }
        await harness.model.launch()
        #expect(await harness.model.sources.importAll(.path("/Users/me/project/package.json")))
        #expect(harness.engine.requests("import.apply").count == 1)
        #expect(harness.model.sources.importing == .idle)
    }

    @Test func settingTheInstalledVersion() async throws {
        let harness = Harness()
        await harness.model.launch()
        let sources = harness.model.sources
        #expect(sources.canSetInstalled)
        let cpython = try #require(sources.targets.first { $0.key == "github.com/python/cpython" })

        #expect(await sources.setInstalled(" 3.14.5 ", for: cpython) == nil)
        #expect(harness.engine.requests("installed.set").last?["version"] as? String == "3.14.5")
        #expect(sources.targets.first { $0.id == cpython.id }?.updateAvailable == true)

        // blank clears it, and the engine is sent null
        harness.engine.script("installed.set", "installed.set/clear")
        #expect(await sources.setInstalled("", for: cpython) == nil)
        let request = try #require(harness.engine.requests("installed.set").last)
        #expect(request.keys.contains("version") && request["version"] is NSNull)
        #expect(sources.targets.first { $0.id == cpython.id }?.installed == nil)

        // a refusal is shown, and nothing changes
        harness.engine.script("installed.set", "installed.set/bad_version")
        let problem = await sources.setInstalled("latest", for: cpython)
        #expect(problem?.contains("numbers to compare") == true)
        #expect(sources.targets.first { $0.id == cpython.id }?.installed == nil)
    }

    @Test func importFormatsFromFileNames() {
        #expect(ImportInput.format(forFileName: "package.json") == "package.json")
        #expect(ImportInput.format(forFileName: "requirements-dev.txt") == "requirements.txt")
        #expect(ImportInput.format(forFileName: "Brewfile") == "Brewfile")
        #expect(ImportInput.format(forFileName: "pyproject.toml") == "pyproject.toml")
        #expect(ImportInput.format(forFileName: "notes.txt") == nil)
    }

    @Test func inboxMarksAndPriorities() async throws {
        let harness = Harness()
        await harness.model.launch()
        let inbox = harness.model.inbox
        let row = try #require(InboxModel.sections(inbox.items, sort: .newest, source: nil).first?.rows.first { $0.target.source == "steam" })
        let url = await inbox.open(row)
        #expect(url?.absoluteString == "https://store.steampowered.com/news/app/440/view/5001")
        #expect(InboxModel.sections(inbox.items, sort: .newest, source: nil).first?.rows.contains { $0.target.source == "steam" } == false)
        await inbox.setPriority(.high, for: row.target.targetKey)
        #expect(harness.engine.requests("priority.set").last?["priority"] as? String == "high")
        #expect(inbox.items.filter { $0.source == "steam" }.allSatisfy { $0.priority == .high })
        await inbox.markAllRead()
        #expect(harness.engine.requests("inbox.mark").last?["all"] as? Bool == true)
        #expect(inbox.unreadCount == 0)
    }
}

final class EngineQueue: @unchecked Sendable {
    private let lock = NSLock()
    private var engines: [FakeEngine]

    init(_ engines: [FakeEngine]) { self.engines = engines }

    func next() throws -> FakeEngine {
        try lock.withLock {
            guard !engines.isEmpty else { throw EngineLaunchError.failed("no more engines") }
            return engines.removeFirst()
        }
    }
}

/// `status/ok` with some fields changed
func statusReply(_ changes: [String: Any]) -> [String: Any] {
    Fixtures.named("status/ok").reply.merging(changes) { _, new in new }
}
