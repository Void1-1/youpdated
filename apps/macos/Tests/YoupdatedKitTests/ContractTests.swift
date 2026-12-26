import Foundation
import Testing
@testable import YoupdatedKit

/// Every fixture decodes into the app models
@Suite struct ContractTests {
    nonisolated(unsafe) static let replyTypes: [String: any Decodable.Type] = [
        "hello": HelloReply.self, "unlock": UnlockReply.self, "lock": LockReply.self, "key.get": KeyReply.self,
        "encryption.enable": EncryptionReply.self, "encryption.change": EncryptionReply.self, "encryption.disable": EncryptionReply.self,
        "status": StatusReply.self,
        "check": CheckReply.self, "inbox.list": InboxPage.self, "inbox.mark": MarkReply.self,
        "inbox.snooze": SnoozeReply.self, "inbox.delete": DeleteReply.self, "upcoming.list": UpcomingReply.self,
        "targets.list": TargetsReply.self,
        "targets.preview": PreviewReply.self, "targets.add": AddReply.self,
        "targets.remove": RemoveReply.self, "import.preview": ImportPreviewReply.self,
        "import.apply": ImportApplyReply.self, "settings.get": SettingsReply.self,
        "settings.set": SettingsReply.self, "priority.set": PriorityReply.self,
        "installed.set": InstalledReply.self,
        "pending.list": PendingReply.self, "pending.add": PendingReply.self,
        "pending.remove": PendingReply.self, "pending.resolve": PendingResolveReply.self,
        "problems.list": ProblemsReply.self, "digest.send": DigestReply.self,
        "snapshot.write": SnapshotReply.self, "config.init": ConfigInitReply.self,
        "shutdown": EmptyReply.self, "icon.get": IconReply.self, "avatar.get": IconReply.self, "app.release": AppReleaseReply.self,
        "privacy.get": PrivacyReply.self, "privacy.set": PrivacyReply.self,
        "notify.get": NotifyReply.self, "notify.set": NotifyReply.self, "notify.test": EmptyReply.self,
        "configs.list": ConfigsReply.self, "configs.set_default": DefaultConfigReply.self,
        "configs.rename": RenameConfigReply.self, "configs.remove": RemoveConfigReply.self,
        "configs.merge": MergeReply.self,
        "filters.get": Filters.self, "filters.set": Filters.self, "filters.preview": FiltersPreview.self,
    ]

    @Test func everyOpHasAReplyType() throws {
        let hello: HelloReply = try Fixtures.reply("hello/ok")
        #expect(Set(hello.ops) == Set(Self.replyTypes.keys))
        let fixtureOps = Set(Fixtures.all.values.map(\.op)).subtracting(["inbox.purge"])
        #expect(fixtureOps.isSubset(of: Set(Self.replyTypes.keys)))
    }

    @Test(arguments: Fixtures.all.keys.sorted())
    func replyDecodes(_ name: String) throws {
        let fixture = Fixtures.named(name)
        let decoder = ContractCoding.decoder()
        let header = try decoder.decode(ReplyHeader.self, from: fixture.replyData)
        #expect(header.id == fixture.request["id"] as? Int)
        if fixture.ok {
            let type = try #require(Self.replyTypes[fixture.op], "no reply type for \(fixture.op)")
            _ = try decoder.decode(type, from: fixture.replyData)
        } else {
            let error = try #require(header.error)
            if case .other(let code) = error.code {
                Issue.record("unknown error code \(code)")
            }
            #expect(!error.message.isEmpty)
        }
        for line in fixture.eventLines {
            let event = try decoder.decode(ReplyHeader.self, from: line)
            #expect(event.event == "progress")
            _ = try decoder.decode(ProgressEvent.self, from: line)
        }
        for line in fixture.afterLines {
            let event = try decoder.decode(ReplyHeader.self, from: line)
            #expect(event.event == "icon")
            #expect(try decoder.decode(IconEvent.self, from: line).keys.count == 1)
        }
    }

    @Test func lastRunClientNamesTheClientThatChecked() throws {
        let other: StatusReply = try Fixtures.reply("status/other_client")
        #expect(other.lastRunBy == .app && other.lastRunClient == "Update Checker")
        let cli: StatusReply = try Fixtures.reply("status/cli_ran")
        #expect(cli.lastRunBy == .cli && cli.lastRunClient == nil)
    }

    @Test func anUnknownLastRunByStillDecodes() throws {
        var reply = Fixtures.named("status/ok").reply
        reply["last_run_by"] = "something_new"
        let data = try JSONSerialization.data(withJSONObject: reply)
        let status = try ContractCoding.decoder().decode(StatusReply.self, from: data)
        #expect(status.lastRunBy == .other)
    }

    @Test func timestampsAreUTCSeconds() throws {
        let page: InboxPage = try Fixtures.reply("inbox.list/ok")
        let item = try #require(page.items.first { $0.id == "i_8f3a1c2e9b7d4a10" })
        #expect(ContractCoding.formatTimestamp(item.foundAt) == "2026-10-29T08:00:04Z")
        #expect(item.published.map(ContractCoding.formatTimestamp) == "2026-10-28T14:02:11Z")
        #expect(item.priority == .high)
        #expect(item.snoozedUntil == nil)
    }

    @Test func ambiguousCarriesChoices() throws {
        let header = try ContractCoding.decoder().decode(
            ReplyHeader.self, from: Fixtures.named("targets.preview/ambiguous").replyData)
        #expect(header.error?.code == .ambiguous)
        #expect(header.error?.choices == ["homebrew", "npm", "pypi"])
    }

    @Test func unknownErrorCodesAndProblemKindsDecode() throws {
        let error = try ContractCoding.decoder().decode(
            EngineError.self, from: Data(#"{"code":"rate_limited","message":"slow down"}"#.utf8))
        #expect(error.code == .other("rate_limited"))
        let problem = try ContractCoding.decoder().decode(
            Problem.self, from: Data(#"{"kind":"plugin","source":"x","target":"-","message":"m"}"#.utf8))
        #expect(problem.kind == .other)
    }

    @Test func targetsCarryTheirInstalledVersion() throws {
        let targets = try Fixtures.reply("targets.list/ok", as: TargetsReply.self).targets
        let cpython = try #require(targets.first { $0.key == "github.com/python/cpython" })
        #expect(cpython.installed == "3.14.5" && cpython.updateAvailable)
        #expect(targets.contains { $0.installed == nil && !$0.updateAvailable })
        // from an engine before installed versions
        let old = try ContractCoding.decoder().decode(Target.self, from: Data(#"""
            {"source":"npm","key":"react","display":"react","priority":"normal","starred":false,
             "last_checked":null,"last_error":null,"unread":0,"latest":null}
            """#.utf8))
        #expect(old.installed == nil && !old.updateAvailable)
        #expect(old.versioned && old.noun == "update")
    }

    @Test func targetsSayWhetherTheirItemsHaveVersions() throws {
        let targets = try Fixtures.reply("targets.list/ok", as: TargetsReply.self).targets
        let channel = try #require(targets.first { $0.source == "youtube" })
        #expect(!channel.versioned && channel.noun == "video")
        let cpython = try #require(targets.first { $0.key == "github.com/python/cpython" })
        #expect(cpython.versioned && cpython.noun == "update")
    }

    @Test func iconIsBase64() throws {
        let found: IconReply = try Fixtures.reply("icon.get/found")
        #expect(found.icon?.mime == "image/png")
        #expect(found.icon?.data.prefix(4) == Data([0x89, 0x50, 0x4E, 0x47]))
        let none: IconReply = try Fixtures.reply("icon.get/none")
        #expect(none.icon == nil)
    }

    @Test func appReleaseHasNotesAndChecksums() throws {
        let reply: AppReleaseReply = try Fixtures.reply("app.release/found")
        let release = reply.release
        #expect(release.notes?.contains("### New") == true)
        #expect(release.published != nil && !release.prerelease)
        let asset = try #require(release.assets.first)
        #expect(asset.name == AppUpdate.assetName(version: "0.12.0"))
        #expect(asset.sha256?.count == 64)
    }

    @Test func snapshotsDecode() throws {
        let files = Fixtures.snapshots
        #expect(files.count == 2)
        for url in files {
            let snapshot = try #require(WidgetSnapshot.read(from: url), "\(url.lastPathComponent)")
            #expect(snapshot.version == 1)
            #expect(snapshot.redacted == snapshot.items.isEmpty)
        }
    }

    /// The params this app sends match requests from fixtures
    @Test(arguments: [
        ("hello/ok", Params.Hello(client: ClientInfo(version: "1.0.0")) as any Encodable & Sendable),
        ("unlock/ok", Params.Unlock(passphrase: "correct horse", key: nil)),
        ("unlock/key", Params.Unlock(passphrase: nil, key: "3q2+7wABAgMEBQYHCAkKCwwNDg8QERITFBUWFxgZGhs=")),
        ("check/targets", Params.Check(sources: nil, targets: [TargetKey(source: "itch", key: "https://foo.itch.io/bar")], notify: nil)),
        ("inbox.list/ok", Params.InboxList(unread: nil, source: nil, target: nil, sort: .newest, limit: 100, cursor: nil)),
        ("inbox.list/page", Params.InboxList(unread: true, source: nil, target: nil, sort: nil, limit: 2, cursor: nil)),
        ("inbox.mark/ids", Params.Mark(read: true, ids: ["i_8f3a1c2e9b7d4a10"], all: nil, source: nil)),
        ("inbox.mark/all", Params.Mark(read: true, ids: nil, all: true, source: nil)),
        ("inbox.snooze/ok", Params.Snooze(ids: ["i_2b9e5d7f0c1a3e44"], minutes: 60)),
        ("inbox.delete/ok", Params.Delete(ids: ["i_8f3a1c2e9b7d4a10"])),
        ("targets.preview/picked", Params.Preview(value: "express", source: "npm")),
        ("targets.preview/unreachable", Params.Preview(value: "wget", source: "homebrew", retry: false)),
        ("digest.send/ok", Params.Digest(wait: nil)),
        ("digest.send/unreachable", Params.Digest(wait: true)),
        ("targets.add/ok", Params.Add(source: "git", entries: ["python/cpython"])),
        ("targets.add/installed", Params.Add(source: "pypi", entries: ["django"], installed: "5.1.4")),
        ("targets.remove/wipe", Params.Remove(source: "steam", key: "440", wipe: true)),
        ("targets.remove/ok", Params.Remove(source: "npm", key: "react", wipe: nil)),
        ("import.preview/content", Params.Import(.content("httpx>=0.27\nrich\n", format: "requirements.txt"))),
        ("import.apply/ok", Params.Import(.path("/Users/me/project/package.json"))),
        ("settings.set/ok", Params.SetSettings(settings: SettingsPatch(digestTime: .some("18:00")))),
        ("privacy.set/tor", Params.SetPrivacy(proxy: "socks5://127.0.0.1:9050", fastMode: nil, confirmUserAgent: nil)),
        ("privacy.set/fast", Params.SetPrivacy(proxy: nil, fastMode: true, confirmUserAgent: nil)),
        ("privacy.set/off", Params.SetPrivacy(proxy: .some(nil), fastMode: false, confirmUserAgent: nil)),
        ("privacy.set/confirm_user_agent", Params.SetPrivacy(proxy: nil, fastMode: nil, confirmUserAgent: true)),
        ("notify.set/webhooks", Params.SetNotify(webhooks: [
            Webhook(url: "https://ntfy.sh/my-private-topic"),
            Webhook(url: "https://example.com/hook", format: "json",
                    headers: [Header(name: "Authorization", value: "Bearer abc123")], priority: .high, digest: false,
                    showInstalled: false),
        ], command: nil)),
        ("notify.set/remove_command", Params.SetNotify(webhooks: [], command: .some(nil))),
        ("notify.test/webhook", Params.TestNotify(
            webhook: Webhook(url: "https://ntfy.sh/my-private-topic", format: "ntfy", priority: .high), command: nil)),
        ("notify.test/command_failed", Params.TestNotify(
            webhook: nil, command: NotifyCommand(run: #"notify-send "{label}" "{title}""#))),
        ("priority.set/ok", Params.SetPriority(source: "steam", key: "440", priority: .high)),
        ("installed.set/ok", Params.SetInstalled(source: "git", key: "github.com/python/cpython", version: "3.14.5")),
        ("installed.set/clear", Params.SetInstalled(source: "git", key: "github.com/python/cpython", version: nil)),
        ("config.init/existing", Params.ConfigInit(selfWatch: true)),
        ("icon.get/found", Params.Icon(source: "steam", key: "440")),
        ("app.release/found", Params.AppRelease(tag: "app-macos-v0.12.0")),
        ("filters.get/ok", Params.Icon(source: "git", key: "github.com/Void1-1/youpdated")),
        ("filters.set/ok", Params.SetFilters(
            source: "pypi", key: "django", match: [], skipPrereleases: true, skipTags: nil, bump: .minor, min: "5.0")),
        ("filters.get/channel", Params.Icon(source: "youtube", key: "UC123")),
        ("filters.set/skip_tags", Params.SetFilters(
            source: "youtube", key: "UC123", match: [], skipPrereleases: false, skipTags: ["short", "upcoming"],
            bump: .any, min: nil)),
        ("filters.preview/ok", Params.PreviewFilters(
            source: "git", key: "github.com/Void1-1/youpdated", match: ["app-macos-v*"],
            skipPrereleases: true, bump: nil, min: nil, refresh: nil)),
        ("filters.preview/fetch_failed", Params.PreviewFilters(
            source: "pypi", key: "django", match: nil, skipPrereleases: nil, bump: nil, min: nil, refresh: nil)),
    ])
    func requestsMatchFixtures(_ name: String, _ params: any Encodable & Sendable) throws {
        let fixture = Fixtures.named(name)
        var expected = fixture.request
        expected.removeValue(forKey: "id")
        expected.removeValue(forKey: "op")
        if name == "hello/ok" {
            expected["client"] = ["name": "Youpdated", "version": "1.0.0", "platform": "macos"]
        }
        let data = try ContractCoding.encoder().encode(params)
        let encoded = try JSONSerialization.jsonObject(with: data) as! [String: Any]
        #expect(NSDictionary(dictionary: encoded).isEqual(to: expected), "\(encoded) != \(expected)")
    }

    @Test func turningTheDigestOffSendsNull() throws {
        let data = try ContractCoding.encoder().encode(SettingsPatch(digestTime: .some(nil)))
        #expect(String(decoding: data, as: UTF8.self) == #"{"digest_time":null}"#)
        let unchanged = try ContractCoding.encoder().encode(SettingsPatch(osNotifications: false))
        #expect(String(decoding: unchanged, as: UTF8.self) == #"{"os_notifications":false}"#)
    }

    @Test func headerNamesKeepTheirSpelling() throws {
        let hook = Webhook(url: "https://example.com", headers: [Header(name: "X-Api_Key", value: "a")])
        let data = try ContractCoding.encoder().encode(hook)
        #expect(String(decoding: data, as: UTF8.self).contains(#"{"name":"X-Api_Key","value":"a"}"#))
        let back = try ContractCoding.decoder().decode(Webhook.self, from: data)
        #expect(back.headers.first?.name == "X-Api_Key")
    }

    @Test func envelopePutsParamsBesideIdAndOp() throws {
        let data = try ContractCoding.encoder().encode(
            RequestEnvelope(id: 7, op: "targets.preview", params: Params.Preview(value: "express", source: nil)))
        #expect(String(decoding: data, as: UTF8.self) == #"{"id":7,"op":"targets.preview","value":"express"}"#)
        let empty = try ContractCoding.encoder().encode(RequestEnvelope(id: 1, op: "status", params: NoParams()))
        #expect(String(decoding: empty, as: UTF8.self) == #"{"id":1,"op":"status"}"#)
    }

    /// Same as the engine's `settings.notify.webhooks` check
    @Test func webhookURLsNeedHTTPAndAHost() {
        for url in ["https://ntfy.sh/topic", "http://127.0.0.1:8787/x", " HTTPS://example.com "] {
            #expect(Webhook.isValidURL(url), "\(url)")
        }
        for url in ["", "fff", "ntfy.sh/topic", "https://", "ftp://example.com", "mailto:a@b.c"] {
            #expect(!Webhook.isValidURL(url), "\(url)")
        }
    }
}

@Suite struct WebhookShowInstalledTests {
    @Test func anOlderEnginesWebhookShowsInstalledVersions() throws {
        let json = #"{"url":"https://ntfy.sh/t","format":null,"sends_as":"ntfy","headers":[],"priority":"normal","digest":true}"#
        let hook = try ContractCoding.decoder().decode(Webhook.self, from: Data(json.utf8))
        #expect(hook.showInstalled)
    }

    @Test func itIsSentOnlyWhenOff() throws {
        let on = try JSONSerialization.jsonObject(with: ContractCoding.encoder().encode(Webhook(url: "https://ntfy.sh/t"))) as? [String: Any]
        #expect(on?["show_installed"] == nil)
        let off = try JSONSerialization.jsonObject(
            with: ContractCoding.encoder().encode(Webhook(url: "https://ntfy.sh/t", showInstalled: false))) as? [String: Any]
        #expect(off?["show_installed"] as? Bool == false)
    }
}
