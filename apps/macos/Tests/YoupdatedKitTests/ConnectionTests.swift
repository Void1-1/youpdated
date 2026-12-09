import Foundation
import Testing
@testable import YoupdatedKit

/// Checks and additions without a connection
@MainActor
@Suite struct ConnectionTests {
    static let lastRun = ContractCoding.parseTimestamp("2026-10-29T08:00:06Z")!

    private func checks(_ harness: Harness) -> Int { harness.engine.requests("check").count }

    @Test func aDueCheckWaitsForANetwork() async {
        let harness = Harness()
        let model = harness.model
        await model.launch()
        model.networkChanged(available: false)
        #expect(model.connection == .offline)
        #expect(model.menuBarState == .offline)
        harness.clock.advance(6 * 3600)
        await model.tick()
        #expect(checks(harness) == 0)
        #expect(model.secondsUntilNextTick() == 3600)

        model.networkChanged(available: true)
        #expect(model.connection == .online)
        #expect(model.secondsUntilNextTick() == 5)
        await model.tick()
        #expect(checks(harness) == 0)
        harness.clock.advance(5)
        await model.tick()
        #expect(checks(harness) == 1)
    }

    @Test func aNetworkComingBackChecksOnlyWhenDue() async {
        let harness = Harness()
        await harness.model.launch()
        harness.model.networkChanged(available: false)
        harness.model.networkChanged(available: true)
        harness.clock.advance(60)
        await harness.model.tick()
        #expect(checks(harness) == 0)
    }

    @Test func reachingNothingIsntACheck() async {
        let harness = Harness { $0.answer("check", with: "check/unreachable") }
        let model = harness.model
        await model.launch()
        let problems = model.problems
        harness.clock.advance(6 * 3600)
        await model.tick()
        #expect(model.connection == .unreachable)
        #expect(model.menuBarState == .offline)
        #expect(model.lastCheck == Self.lastRun)
        #expect(model.problems == problems)
        #expect(model.appProblems.isEmpty)

        // tried again after 2 minutes, then 5, then 15
        for (wait, count) in [(120.0, 2), (300, 3), (900, 4)] {
            #expect(model.secondsUntilNextTick() == wait)
            harness.clock.advance(wait - 1)
            await model.tick()
            #expect(checks(harness) == count - 1)
            harness.clock.advance(1)
            await model.tick()
            #expect(checks(harness) == count)
        }

        harness.engine.answer("check", with: "check/ok")
        harness.clock.advance(1800)
        await model.tick()
        #expect(model.connection == .online)
        #expect(model.menuBarState != .offline)
    }

    @Test func anotherNetworkIsTriedSooner() async {
        let harness = Harness { $0.script("check", "check/unreachable") }
        await harness.model.launch()
        await harness.model.checkNow()
        #expect(harness.model.connection == .unreachable)
        harness.model.networkChanged(available: true)
        harness.clock.advance(5)
        await harness.model.tick()
        #expect(checks(harness) == 2)
        #expect(harness.model.connection == .online)
    }

    @Test func checkNowStillTriesWhileOffline() async {
        let harness = Harness()
        await harness.model.launch()
        harness.model.networkChanged(available: false)
        await harness.model.checkNow()
        #expect(checks(harness) == 1)
    }

    @Test func oneTargetsServerBeingDownIsItsOwnProblem() async {
        let harness = Harness { $0.answer("check", with: "check/unreachable") }
        let model = harness.model
        await model.launch()
        await model.checkNow(targets: [TargetKey(source: "npm", key: "react")])
        #expect(model.connection == .online)
        #expect(model.problems.contains { $0.key == "react" })
    }

    @Test func retryingAProblemOfflineKeepsIt() async throws {
        let harness = Harness { $0.answer("check", with: "check/unreachable") }
        let model = harness.model
        await model.launch()
        model.networkChanged(available: false)
        let problem = try #require(model.problems.first { $0.kind == .source })
        await model.retry(problem)
        #expect(model.problems.contains(problem))
    }

    @Test func aCheckThatFailsIsntRetriedEverySecond() async {
        let harness = Harness { $0.answer("check", reply: [
            "ok": false, "error": ["code": "proxy_unreachable", "message": "cannot reach the proxy at 127.0.0.1:9050"],
        ]) }
        let model = harness.model
        await model.launch()
        harness.clock.advance(6 * 3600)
        await model.tick()
        #expect(model.appProblems.count == 1)
        #expect(model.secondsUntilNextTick() == 120)
        model.networkChanged(available: false)
        await model.checkNow()
        #expect(model.appProblems.count == 1)
    }

    @Test func followingOfflineWaitsThenAdds() async throws {
        let harness = Harness {
            $0.answer("targets.preview", with: "targets.preview/unreachable")
            $0.answer("pending.resolve", with: "pending.resolve/ok")
        }
        let model = harness.model
        await model.launch()
        model.networkChanged(available: false)
        model.add.fill("wget")
        await model.sources.preview("wget", source: "homebrew")
        #expect(model.add.waitsForConnection)
        #expect(model.add.canFollow)
        model.add.priority = .high
        model.add.installed = " 1.25.0 "
        await model.add.follow()
        #expect(model.sources.add == .added([]))
        let request = try #require(harness.engine.requests("pending.add").last)
        #expect(request["value"] as? String == "formula/wget")
        #expect(request["source"] as? String == "homebrew")
        #expect(request["priority"] as? String == "high")
        #expect(request["installed"] as? String == "1.25.0")
        #expect(harness.engine.requests("targets.add").isEmpty)
        #expect(model.sources.pending.map(\.display) == ["wget"])
        #expect(model.feed.layout.heading.line.hasSuffix("1 pending"))

        harness.clock.advance(600)
        await model.tick()
        #expect(harness.engine.requests("pending.resolve").isEmpty)

        model.networkChanged(available: true)
        harness.clock.advance(5)
        harness.engine.answer("pending.resolve", reply: Fixtures.named("pending.resolve/ok").reply.merging(["items": []]) { $1 })
        await model.tick()
        #expect(harness.engine.requests("pending.resolve").count == 1)
        #expect(model.sources.pending.isEmpty)
        // its first check
        let targets = harness.engine.requests("check").last?["targets"] as? [[String: String]]
        #expect(targets == [["source": "homebrew", "key": "formula/wget"]])
    }

    @Test func whatOnlyALookupCanPlaceWaitsAsTyped() async throws {
        let harness = Harness { $0.answer("targets.preview", with: "targets.preview/unreachable_lookup") }
        let model = harness.model
        await model.launch()
        let video = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        await model.sources.preview(video)
        #expect(model.sources.add == .unplaced(video))
        await model.add.follow()
        let request = try #require(harness.engine.requests("pending.add").last)
        #expect(request["value"] as? String == video)
        #expect(request["source"] == nil)
    }

    @Test func anOlderEngineFollowsRightAway() async {
        let harness = Harness {
            var hello = Fixtures.named("hello/ok").reply
            hello["ops"] = (hello["ops"] as! [String]).filter { !$0.hasPrefix("pending.") }
            $0.answer("hello", reply: hello)
            $0.answer("targets.preview", with: "targets.preview/unreachable")
        }
        await harness.model.launch()
        #expect(!harness.engine.ops.contains("pending.list"))
        await harness.model.sources.preview("wget", source: "homebrew")
        #expect(!harness.model.add.waitsForConnection)
        await harness.model.add.follow()
        #expect(harness.engine.requests("targets.add").count == 1)
    }

    @Test func pendingAdditionsStopWhenNothingConnects() async {
        let items = (1...4).map { n -> [String: Any] in
            ["id": "p\(n)", "value": "pkg\(n)", "source": "npm", "display": "pkg\(n)", "priority": "normal",
             "installed": NSNull(), "added_at": "2026-10-29T13:05:00Z", "error": NSNull()]
        }
        let harness = Harness {
            $0.answer("pending.list", reply: ["ok": true, "items": items])
            $0.answer("pending.resolve", reply: ["ok": true, "targets": [], "unreachable": true, "items": items])
        }
        await harness.model.launch()
        let asked = { harness.engine.requests("pending.resolve").compactMap { $0["item"] as? String } }
        #expect(asked() == ["p1", "p2"])
        #expect(harness.model.sources.resolving == nil)
        await harness.model.tick()
        #expect(asked().count == 2)
        #expect(harness.model.secondsUntilNextTick() == 120)
        harness.clock.advance(120)
        await harness.model.tick()
        #expect(asked() == ["p1", "p2", "p3", "p4"])
    }

    @Test func oneThatCantBeAddedWaitsForYou() async throws {
        let harness = Harness {
            $0.answer("pending.list", reply: ["ok": true, "items": [
                (Fixtures.named("pending.list/two").reply["items"] as! [[String: Any]])[0],
            ]])
            var failed = Fixtures.named("pending.resolve/failed").reply
            failed["items"] = [(failed["items"] as! [[String: Any]])[0]]
            $0.answer("pending.resolve", reply: failed)
        }
        let model = harness.model
        await model.launch()
        let item = try #require(model.sources.pending.first)
        #expect(item.error != nil)
        harness.clock.advance(3600)
        await model.tick()
        #expect(harness.engine.requests("pending.resolve").count == 1)
        await model.addPending(item)
        #expect(harness.engine.requests("pending.resolve").count == 2)
    }

    @Test func pendingAdditionsCanBeCanceled() async throws {
        let harness = Harness { $0.answer("pending.list", with: "pending.list/two") }
        let model = harness.model
        model.networkChanged(available: false)
        await model.launch()
        #expect(model.sources.pending.count == 2)
        await model.sources.cancelPending(model.sources.pending[0])
        #expect(harness.engine.requests("pending.remove").last?["ids"] as? [String] == ["5f1c0a9be27d4e83"])
        #expect(model.sources.pending.count == 1)
        harness.engine.answer("pending.remove", with: "pending.remove/all")
        await model.sources.cancelPending(nil)
        #expect(harness.engine.requests("pending.remove").last?["ids"] == nil)
        #expect(model.sources.pending.isEmpty)
    }

    /// A digest set for 18:00 that's due, an hour after a check
    private func digestDue(_ harness: Harness) async {
        await harness.model.launch()
        await harness.model.update(SettingsPatch(digestTime: .some("18:00")))
        harness.engine.answer("check", with: "check/unreachable")
        harness.engine.answer("digest.send", with: "digest.send/unreachable")
        harness.model.networkChanged(available: false)
        harness.clock.set("2026-10-29T18:00:01Z")
        await harness.model.tick()
    }

    private func digests(_ harness: Harness) -> [Bool] {
        harness.engine.requests("digest.send").map { $0["wait"] as? Bool ?? false }
    }

    @Test func aDigestWaitsForItsWebhooks() async {
        let harness = Harness()
        let model = harness.model
        await digestDue(harness)
        #expect(digests(harness) == [true])
        #expect(harness.platform.posted.isEmpty)
        harness.clock.advance(3600)
        await model.tick()
        #expect(digests(harness).count == 1)

        model.networkChanged(available: true)
        harness.clock.advance(5)
        await model.tick()
        #expect(model.connection == .unreachable)
        #expect(digests(harness) == [true, true])

        harness.engine.answer("digest.send", with: "digest.send/ok")
        harness.clock.advance(120)
        await model.tick()
        #expect(digests(harness) == [true, true, true])
        #expect(harness.platform.posted.last?.title == "Team Fortress 2")
        harness.clock.advance(3600)
        await model.tick()
        #expect(digests(harness).count == 3)
    }

    @Test func aWebhookThatsGoneDoesntHoldTheDigestForever() async {
        let harness = Harness()
        await digestDue(harness)
        harness.engine.answer("check", with: "check/ok")
        harness.engine.answer("digest.send", with: "digest.send/ok")
        harness.model.networkChanged(available: true)
        harness.clock.advance(5)
        await harness.model.tick()
        #expect(digests(harness) == [true, false])
        harness.clock.set("2026-10-30T18:00:01Z")
        await harness.model.tick()
        #expect(digests(harness) == [true, false, true])
    }

    @Test func lookupsWithoutAConnectionAreTriedOnce() async {
        let harness = Harness()
        let model = harness.model
        await model.launch()
        let retries = { harness.engine.requests("targets.preview").map { $0["retry"] as? Bool ?? true } }
        await model.sources.preview("react")
        harness.engine.script("targets.preview", "targets.preview/unreachable")
        await model.sources.preview("wget", source: "homebrew")
        await model.sources.preview("react")
        await model.sources.preview("react")
        model.networkChanged(available: false)
        await model.sources.preview("react")
        #expect(retries() == [true, true, false, true, false])
    }

    @Test func theHeadingSaysOffline() {
        let last = Self.lastRun
        var utc = Calendar(identifier: .gregorian)
        utc.timeZone = TimeZone(identifier: "UTC")!
        utc.locale = Locale(identifier: "en_US")
        func line(_ status: FeedStatus) -> String {
            Feed.heading(unread: [], status: status, now: last, calendar: utc).line
                .replacingOccurrences(of: "\u{202F}", with: " ")
        }
        #expect(line(FeedStatus(lastCheck: last, connection: .offline, pending: 2)) == "Offline · Checked 8:00 AM · 2 pending")
        #expect(line(FeedStatus(lastCheck: last, connection: .unreachable)) == "No connection · Checked 8:00 AM")
        #expect(line(FeedStatus(lastCheck: last, checking: true, connection: .offline)) == "Checking…")
    }
}
