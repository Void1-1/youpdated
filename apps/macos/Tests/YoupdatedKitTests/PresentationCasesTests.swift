import Foundation
import Testing
@testable import YoupdatedKit

@Suite struct PresentationCasesTests {
    struct Cases: Decodable {
        struct TargetCase: Decodable {
            let source: String
            let key: String
            let display: String
            let hash: UInt32
            let color: Int
            let colorName: String
            let initials: String
            let label: String
        }

        struct SinceCase: Decodable {
            let now: String
            let found: String
            let says: String
        }

        struct InstalledCase: Decodable {
            let installed: String?
            let latest: String
            let updateAvailable: Bool
            let says: String
        }

        struct UpcomingDueCase: Decodable {
            let now: String
            let due: String?
            let says: String
        }

        struct LatestTitleCase: Decodable {
            let version: String?
            let title: String
            let says: String?
        }

        let palette: [String]
        let targets: [TargetCase]
        let since: [SinceCase]
        let installed: [InstalledCase]
        struct SkipTagCase: Decodable {
            let tag: String
            let says: String
        }

        struct ConnectionCase: Decodable {
            let connection: String
            let says: String?
        }

        struct PendingCase: Decodable {
            let count: Int
            let says: String
        }

        struct LogRedactionCase: Decodable {
            let home: String
            let text: String
            let says: String
        }

        struct ConfigNameCase: Decodable {
            let typed: String
            let name: String?
            let says: String?
        }

        let configName: [ConfigNameCase]
        let connection: [ConnectionCase]
        let pending: [PendingCase]
        let logRedaction: [LogRedactionCase]
        let latestTitle: [LatestTitleCase]
        let upcomingDue: [UpcomingDueCase]
        let skipTag: [SkipTagCase]
    }

    static let cases: Cases = {
        let url = Fixtures.root
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()  // apps
            .appending(path: "shared/presentation-cases.json")
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return try! decoder.decode(Cases.self, from: Data(contentsOf: url))
    }()

    @Test func paletteOrder() {
        #expect(Monogram.palette.map(\.name) == Self.cases.palette)
    }

    @Test(arguments: cases.targets.map { $0.key })
    func target(_ key: String) throws {
        let item = try #require(Self.cases.targets.first { $0.key == key })
        #expect(Monogram.hash("\(item.source):\(item.key)") == item.hash)
        let monogram = Monogram(source: item.source, key: item.key, display: item.display)
        #expect(monogram.colorIndex == item.color)
        #expect(monogram.color.name == item.colorName)
        #expect(monogram.initials == item.initials)
        #expect(SourceLabel.label(source: item.source, key: item.key) == item.label)
    }

    /// Times are local
    @Test(arguments: cases.since.map { "\($0.now)|\($0.found)" })
    func since(_ pair: String) throws {
        let item = try #require(Self.cases.since.first { "\($0.now)|\($0.found)" == pair })
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "UTC")!
        calendar.locale = Locale(identifier: "en_US")
        let parse = { (text: String) in try #require(ContractCoding.parseTimestamp(text + "Z")) }
        #expect(Feed.since(try parse(item.found), now: try parse(item.now), calendar: calendar) == item.says)
    }

    /// When an upcoming item is due
    @Test(arguments: cases.upcomingDue.indices)
    func upcomingDue(_ index: Int) throws {
        let item = Self.cases.upcomingDue[index]
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "UTC")!
        calendar.locale = Locale(identifier: "en_US")
        let parse = { (text: String) in try #require(ContractCoding.parseTimestamp(text + "Z")) }
        let due = try item.due.map { try parse($0) }
        #expect(Feed.due(due, now: try parse(item.now), calendar: calendar) == item.says)
    }

    /// Following's version column
    @Test(arguments: cases.installed.indices)
    func installed(_ index: Int) throws {
        let item = Self.cases.installed[index]
        var target = try #require(try Fixtures.reply("targets.list/ok", as: TargetsReply.self).targets.first { !$0.starred })
        target.latest = Target.Latest(version: item.latest, title: item.latest, published: nil)
        target.installed = item.installed
        target.updateAvailable = item.updateAvailable
        let row = try #require(Following.build(targets: [target], items: []).groups.first?.rows.first)
        #expect(row.text == item.says)
    }

    @Test(arguments: cases.latestTitle.indices)
    func latestTitle(_ index: Int) throws {
        let item = Self.cases.latestTitle[index]
        var target = try #require(try Fixtures.reply("targets.list/ok", as: TargetsReply.self).targets.first { !$0.starred })
        target.latest = Target.Latest(version: item.version, title: item.title, published: nil)
        let row = try #require(Following.build(targets: [target], items: []).groups.first?.rows.first)
        #expect(row.latestTitle == item.says)
    }

    @Test func connection() {
        let all: [String: Connection] = ["online": .online, "offline": .offline, "unreachable": .unreachable]
        for item in Self.cases.connection {
            #expect(Wording.connection(all[item.connection]!) == item.says)
        }
    }

    /// The CLI's `check_name` accepts and saves the same names
    @Test(arguments: cases.configName.indices)
    func configName(_ index: Int) {
        let item = Self.cases.configName[index]
        #expect(ConfigName(item.typed)?.value == item.name)
        #expect(ConfigName(item.typed)?.display == item.says)
    }

    @Test func logRedaction() {
        for item in Self.cases.logRedaction {
            #expect(AppLog.redact(item.text, home: item.home) == item.says)
        }
    }

    @Test func pending() {
        for item in Self.cases.pending {
            #expect(Wording.pending(item.count) == item.says)
        }
    }

    @Test(arguments: cases.skipTag.indices)
    func skipTag(_ index: Int) {
        let item = Self.cases.skipTag[index]
        #expect(FiltersText.skipTag(item.tag) == item.says)
    }
}
