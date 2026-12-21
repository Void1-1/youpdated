import Foundation
import Testing
@testable import YoupdatedKit

private func day(_ year: Int, _ month: Int, _ date: Int) -> CalendarDay {
    CalendarDay(year: year, month: month, day: date)
}

private let everything = Set(SeasonalIcon.allCases)

private func icon(_ value: CalendarDay, _ enabled: Set<SeasonalIcon> = everything, southern: Bool = false,
                  region: String? = "US") -> SeasonalIcon? {
    SeasonalCalendar.icon(on: value, enabled: enabled, southern: southern, region: region)
}

private func run(from start: CalendarDay, days: Int, _ enabled: Set<SeasonalIcon> = everything,
                 southern: Bool = false) -> [SeasonalIcon?] {
    (0..<days).map { icon(start.adding(days: $0), enabled, southern: southern) }
}

@Suite struct SeasonalCalendarTests {
    @Test func theEndOf2027FollowsTheDesignsPriorityRules() {
        #expect(run(from: day(2027, 12, 20), days: 14) == [
            nil, .winter, .winter, .winter,
            .hanukkah, .christmas, .hanukkah, .hanukkah, .hanukkah, .hanukkah, .hanukkah, .hanukkah,
            .newYear, nil,
        ])
    }

    @Test func turningOneOffHandsItsDaysToTheNext() {
        var enabled = everything
        enabled.remove(.hanukkah)
        #expect(run(from: day(2027, 12, 23), days: 10, enabled) == [
            .winter, .christmas, .christmas, .kwanzaa, .kwanzaa, .kwanzaa, .kwanzaa, .kwanzaa, .kwanzaa, .newYear,
        ])
        #expect(icon(day(2027, 12, 25), [.winter]) == .winter)
        #expect(icon(day(2027, 12, 25), []) == nil)
    }

    @Test func movingHolidaysLandOnTheDesignsDatesFor2027() {
        let expected: [(SeasonalIcon, CalendarDay, Int)] = [
            (.lunarNewYear, day(2027, 2, 6), 1),
            (.ramadan, day(2027, 2, 8), 29),
            (.eidAlFitr, day(2027, 3, 9), 2),
            (.nowruz, day(2027, 3, 21), 1),
            (.holi, day(2027, 3, 22), 1),
            (.easter, day(2027, 3, 28), 1),
            (.passover, day(2027, 4, 22), 8),
            (.easter, day(2027, 5, 2), 1),
            (.eidAlAdha, day(2027, 5, 16), 2),
            (.vesak, day(2027, 5, 20), 1),
            (.midAutumn, day(2027, 9, 15), 1),
            (.roshHashanah, day(2027, 10, 2), 2),
            (.diwali, day(2027, 10, 29), 1),
            (.thanksgiving, day(2027, 11, 25), 1),
            (.hanukkah, day(2027, 12, 24), 9),
        ]
        let all = SeasonalCalendar.occurrences(year: 2027, southern: false, region: "US")
        for (icon, start, days) in expected {
            #expect(all.contains(IconOccurrence(icon, start, days: days)), "\(icon) on \(start) for \(days)")
        }
        #expect(day(2027, 12, 24).adding(days: 8) == day(2028, 1, 1))
    }

    @Test func easterInBothCalendars() {
        #expect(SeasonalCalendar.western(2025) == day(2025, 4, 20))
        #expect(SeasonalCalendar.orthodox(2025) == day(2025, 4, 20))
        #expect(SeasonalCalendar.western(2026) == day(2026, 4, 5))
        #expect(SeasonalCalendar.orthodox(2026) == day(2026, 4, 12))
        #expect(SeasonalCalendar.western(2028) == day(2028, 4, 16))
    }

    @Test func canadaHasThanksgivingInOctober() {
        let canada = SeasonalCalendar.occurrences(year: 2027, southern: false, region: "CA")
        #expect(canada.contains(IconOccurrence(.thanksgiving, day(2027, 10, 11))))
        #expect(icon(day(2027, 11, 25), region: "CA") == nil)
    }

    @Test func aSingleDayWinsOverALongerWindowAndAHolidayOverASeason() {
        #expect(icon(day(2027, 2, 13)) == .ramadan)
        #expect(icon(day(2027, 2, 14)) == .valentines)
        #expect(run(from: day(2027, 3, 20), days: 4) == [.spring, .nowruz, .holi, .spring])
        #expect(run(from: day(2027, 10, 29), days: 5) == [.diwali, .halloween, .halloween, .diaDeLosMuertos, .diaDeLosMuertos])
    }

    @Test func theSouthHasItsOwnSeasonsAndSummerChristmas() {
        #expect(run(from: day(2027, 12, 13), days: 9, [.summer, .winter], southern: true) == [
            nil, .summer, .summer, .summer, .summer, .summer, .summer, .summer, nil,
        ])
        #expect(icon(day(2027, 3, 20), [.spring, .autumn], southern: true) == .autumn)
        #expect(icon(day(2027, 6, 21), [.winter], southern: true) == .winter)
        #expect(icon(day(2027, 9, 22), [.spring], southern: true) == .spring)
        #expect(SeasonalIcon.christmas.assetName(southern: true) == "SeasonalIcon-christmas-south")
        #expect(SeasonalIcon.christmas.assetName(southern: false) == "SeasonalIcon-christmas-north")
        #expect(SeasonalIcon.summer.assetName(southern: true) == SeasonalIcon.summer.assetName(southern: false))
    }

    @Test func twoRamadansIn2030() {
        let ramadans = SeasonalCalendar.occurrences(year: 2030, southern: false, region: nil).filter { $0.icon == .ramadan }
        #expect(ramadans.map(\.start) == [day(2030, 1, 5), day(2030, 12, 26)])
        #expect(icon(day(2031, 1, 10), [.ramadan]) == .ramadan)
    }

    @Test func everyIconComesUpWithinAYear() {
        for southern in [false, true] {
            for icon in SeasonalIcon.allCases {
                let next = SeasonalCalendar.next(icon, from: day(2027, 1, 1), southern: southern, region: "US")
                #expect(next.map { $0.start < day(2028, 1, 1) } == true, "\(icon)")
            }
        }
        #expect(SeasonalCalendar.next(.ramadan, from: day(2027, 3, 1), southern: false, region: nil)?.start == day(2027, 2, 8))
    }

    @Test func everyIconHasAnImageSetAndEverySVGIsUsed() throws {
        let macos = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        let catalog = macos.appending(path: "Resources/Assets.xcassets/SeasonalIcons")
        let sets = Set(try FileManager.default.contentsOfDirectory(atPath: catalog.path)
            .filter { $0.hasSuffix(".imageset") }.map { String($0.dropLast(".imageset".count)) })
        let names = Set(SeasonalIcon.allCases.flatMap { [$0.assetName(southern: false), $0.assetName(southern: true)] })
        #expect(names == sets)
        let svgs = try FileManager.default.contentsOfDirectory(
            atPath: macos.deletingLastPathComponent().appending(path: "shared/seasonal-icons").path)
        #expect(Set(svgs.map { "SeasonalIcon-" + $0.replacingOccurrences(of: ".svg", with: "") }) == sets)
    }
}

@Suite struct AppIconOptionsTests {
    @Test func offByDefaultSoTheOriginalShows() {
        #expect(AppIconOptions.standard.icon(on: day(2027, 12, 25), region: "US") == nil)
    }

    @Test func theChosenDefaultShowsWhenNoSeasonalIconIsUp() {
        let options = AppIconOptions(enabled: [.christmas], base: .summer)
        #expect(options.icon(on: day(2027, 12, 25), region: "US") == .christmas)
        #expect(options.icon(on: day(2027, 12, 26), region: "US") == .summer)
        #expect(options.assetName(on: day(2027, 12, 25), region: "AU") == "SeasonalIcon-christmas-south")
    }

    @Test func theHemisphereFollowsTheRegionUnlessSet() {
        #expect(AppIconOptions(hemisphere: .automatic).isSouthern(region: "AU"))
        #expect(AppIconOptions(hemisphere: .automatic).isSouthern(region: "nz"))
        #expect(!AppIconOptions(hemisphere: .automatic).isSouthern(region: "US"))
        #expect(!AppIconOptions(hemisphere: .automatic).isSouthern(region: nil))
        #expect(AppIconOptions(hemisphere: .southern).isSouthern(region: "US"))
        #expect(!AppIconOptions(hemisphere: .northern).isSouthern(region: "AU"))
    }

    @Test func iconsALaterVersionAddedAreDropped() throws {
        let json = #"{"enabled": ["halloween", "groundhog-day"], "base": "groundhog-day"}"#
        let options = try JSONDecoder().decode(AppIconOptions.self, from: Data(json.utf8))
        #expect(options == AppIconOptions(enabled: [.halloween]))
        let again = try JSONDecoder().decode(AppIconOptions.self, from: JSONEncoder().encode(AppIconOptions(enabled: [.easter, .winter], base: .spring, hemisphere: .southern)))
        #expect(again == AppIconOptions(enabled: [.easter, .winter], base: .spring, hemisphere: .southern))
    }

    @MainActor @Test func storedWithTheAppNotTheEngine() throws {
        let name = "AppIconOptionsTests-\(UUID().uuidString)"
        let suite = try #require(UserDefaults(suiteName: name))
        defer { suite.removePersistentDomain(forName: name) }
        let defaults = AppDefaults(suite)
        #expect(defaults.presence == .menuBar)
        #expect(defaults.appIcon == .standard)
        defaults.presence = .dock
        defaults.appIcon = AppIconOptions(enabled: [.diwali], base: .autumn)
        let reread = AppDefaults(suite)
        #expect(reread.presence == .dock)
        #expect(reread.appIcon == AppIconOptions(enabled: [.diwali], base: .autumn))
    }

    @Test func presenceSaysWhatShows() {
        #expect(AppPresence.menuBar.showsMenuBarItem && !AppPresence.menuBar.showsDockIcon)
        #expect(!AppPresence.dock.showsMenuBarItem && AppPresence.dock.showsDockIcon)
        #expect(AppPresence.both.showsMenuBarItem && AppPresence.both.showsDockIcon)
    }
}
