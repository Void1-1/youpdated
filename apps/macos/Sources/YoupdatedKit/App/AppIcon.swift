import Foundation

/// Where Youpdated shows itself: Settings → General
public enum AppPresence: String, Codable, CaseIterable, Sendable {
    /// An agent app with only the menu bar item (default)
    case menuBar
    /// A regular app with a Dock icon, its unread count as the badge, and no menu bar item
    case dock
    case both

    public var showsMenuBarItem: Bool { self != .dock }
    public var showsDockIcon: Bool { self != .menuBar }

    public var title: String {
        switch self {
        case .menuBar: String(localized: "Menu Bar")
        case .dock: String(localized: "Dock")
        case .both: String(localized: "Menu Bar and Dock")
        }
    }
}

/// A date with no time or time zone, for holidays
public struct CalendarDay: Hashable, Comparable, Sendable, CustomStringConvertible {
    public let year: Int
    public let month: Int
    public let day: Int

    public init(year: Int, month: Int, day: Int) {
        self.year = year
        self.month = month
        self.day = day
    }

    public init(_ date: Date, calendar: Calendar = .current) {
        var gregorian = Calendar(identifier: .gregorian)
        gregorian.timeZone = calendar.timeZone
        let day = gregorian.dateComponents([.year, .month, .day], from: date)
        self.init(year: day.year ?? 1970, month: day.month ?? 1, day: day.day ?? 1)
    }

    private static let utc: Calendar = {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "UTC")!
        return calendar
    }()

    private var date: Date {
        Self.utc.date(from: DateComponents(year: year, month: month, day: day)) ?? .distantPast
    }

    public func adding(days: Int) -> CalendarDay {
        CalendarDay(Self.utc.date(byAdding: .day, value: days, to: date) ?? date, calendar: Self.utc)
    }

    public func days(to other: CalendarDay) -> Int {
        Self.utc.dateComponents([.day], from: date, to: other.date).day ?? 0
    }

    var weekday: Int { Self.utc.component(.weekday, from: date) }

    /// Midnight in `calendar`'s time zone
    public func start(in calendar: Calendar) -> Date {
        var gregorian = Calendar(identifier: .gregorian)
        gregorian.timeZone = calendar.timeZone
        return gregorian.date(from: DateComponents(year: year, month: month, day: day)) ?? .distantPast
    }

    public static func < (lhs: CalendarDay, rhs: CalendarDay) -> Bool {
        (lhs.year, lhs.month, lhs.day) < (rhs.year, rhs.month, rhs.day)
    }

    public var description: String { String(format: "%04d-%02d-%02d", year, month, day) }
}

/// The holiday and season app icons in the asset catalog
/// Rendered from apps/shared/seasonal-icons by scripts/seasonal-icons.sh
public enum SeasonalIcon: String, Codable, CaseIterable, Sendable, Identifiable {
    case newYear = "new-year"
    case valentines
    case stPatricks = "st-patricks"
    case halloween
    case diaDeLosMuertos = "dia-de-los-muertos"
    case christmas
    case kwanzaa
    case lunarNewYear = "lunar-new-year"
    case ramadan
    case eidAlFitr = "eid-al-fitr"
    case nowruz
    case holi
    case easter
    case passover
    case eidAlAdha = "eid-al-adha"
    case vesak
    case midAutumn = "mid-autumn"
    case roshHashanah = "rosh-hashanah"
    case diwali
    case thanksgiving
    case hanukkah
    case spring
    case summer
    case autumn
    case winter

    public enum Category: String, CaseIterable, Sendable, Identifiable {
        case fixedHolidays, movingHolidays, seasons

        public var id: String { rawValue }

        public var title: String {
            switch self {
            case .fixedHolidays: String(localized: "Fixed-Date Holidays")
            case .movingHolidays: String(localized: "Moving Holidays")
            case .seasons: String(localized: "Seasons")
            }
        }

        public var icons: [SeasonalIcon] { SeasonalIcon.allCases.filter { $0.category == self } }
    }

    public var id: String { rawValue }

    public var category: Category {
        switch self {
        case .newYear, .valentines, .stPatricks, .halloween, .diaDeLosMuertos, .christmas, .kwanzaa: .fixedHolidays
        case .spring, .summer, .autumn, .winter: .seasons
        default: .movingHolidays
        }
    }

    public var title: String {
        switch self {
        case .newYear: String(localized: "New Year")
        case .valentines: String(localized: "Valentine's Day")
        case .stPatricks: String(localized: "St. Patrick's Day")
        case .halloween: String(localized: "Halloween")
        case .diaDeLosMuertos: String(localized: "Día de los Muertos")
        case .christmas: String(localized: "Christmas")
        case .kwanzaa: String(localized: "Kwanzaa")
        case .lunarNewYear: String(localized: "Lunar New Year")
        case .ramadan: String(localized: "Ramadan")
        case .eidAlFitr: String(localized: "Eid al-Fitr")
        case .nowruz: String(localized: "Nowruz")
        case .holi: String(localized: "Holi")
        case .easter: String(localized: "Easter")
        case .passover: String(localized: "Passover")
        case .eidAlAdha: String(localized: "Eid al-Adha")
        case .vesak: String(localized: "Vesak")
        case .midAutumn: String(localized: "Mid-Autumn Festival")
        case .roshHashanah: String(localized: "Rosh Hashanah")
        case .diwali: String(localized: "Diwali")
        case .thanksgiving: String(localized: "Thanksgiving")
        case .hanukkah: String(localized: "Hanukkah")
        case .spring: String(localized: "Spring")
        case .summer: String(localized: "Summer")
        case .autumn: String(localized: "Autumn")
        case .winter: String(localized: "Winter")
        }
    }

    public func assetName(southern: Bool) -> String {
        switch self {
        case .christmas: "SeasonalIcon-christmas-\(southern ? "south" : "north")"
        default: "SeasonalIcon-\(rawValue)"
        }
    }

    var isSeason: Bool { category == .seasons }
}

public struct IconOccurrence: Hashable, Sendable {
    public let icon: SeasonalIcon
    public let start: CalendarDay
    public let days: Int
    let singleDays: Set<CalendarDay>

    init(_ icon: SeasonalIcon, _ start: CalendarDay, days: Int = 1, singleDays: Set<CalendarDay> = []) {
        self.icon = icon
        self.start = start
        self.days = days
        self.singleDays = singleDays
    }

    public var end: CalendarDay { start.adding(days: days - 1) }

    public func contains(_ day: CalendarDay) -> Bool { start <= day && day <= end }

    func rank(on day: CalendarDay) -> Int {
        if icon.isSeason { return 2 }
        return days == 1 || singleDays.contains(day) ? 0 : 1
    }
}

/// Which seasonal icon a day gets
public enum SeasonalCalendar {
    /// Regions mostly south of the equator, for the automatic hemisphere
    public static let southernRegions: Set<String> = [
        "AR", "AO", "AU", "BO", "BR", "BW", "CK", "CL", "FJ", "LS", "MG", "MU", "MW", "MZ", "NA", "NC",
        "NU", "NZ", "PE", "PF", "PG", "PY", "RE", "SB", "SZ", "TO", "TV", "UY", "VU", "WS", "YT", "ZA", "ZM", "ZW",
    ]

    /// The icon for `day` among `enabled`
    public static func icon(on day: CalendarDay, enabled: Set<SeasonalIcon>, southern: Bool, region: String?) -> SeasonalIcon? {
        guard !enabled.isEmpty else { return nil }
        let candidates = (occurrences(year: day.year - 1, southern: southern, region: region)
            + occurrences(year: day.year, southern: southern, region: region))
            .filter { enabled.contains($0.icon) && $0.contains(day) }
        return candidates.min { a, b in
            let (ra, rb) = (a.rank(on: day), b.rank(on: day))
            if ra != rb { return ra < rb }
            if a.start != b.start { return a.start < b.start }
            if a.days != b.days { return a.days > b.days }
            return order(a.icon) < order(b.icon)
        }?.icon
    }

    public static func next(_ icon: SeasonalIcon, from day: CalendarDay, southern: Bool, region: String?) -> IconOccurrence? {
        (day.year - 1...day.year + 1)
            .flatMap { occurrences(year: $0, southern: southern, region: region) }
            .filter { $0.icon == icon && $0.end >= day }
            .min { $0.start < $1.start }
    }

    private static func order(_ icon: SeasonalIcon) -> Int {
        SeasonalIcon.allCases.firstIndex(of: icon) ?? 0
    }

    /// Every window that starts in `year`
    public static func occurrences(year: Int, southern: Bool, region: String?) -> [IconOccurrence] {
        func day(_ month: Int, _ day: Int) -> CalendarDay { CalendarDay(year: year, month: month, day: day) }
        var all: [IconOccurrence] = [
            IconOccurrence(.newYear, day(1, 1)),
            IconOccurrence(.valentines, day(2, 14)),
            IconOccurrence(.stPatricks, day(3, 17)),
            IconOccurrence(.halloween, day(10, 30), days: 2, singleDays: [day(10, 31)]),
            IconOccurrence(.diaDeLosMuertos, day(11, 1), days: 2),
            IconOccurrence(.christmas, day(12, 24), days: 2, singleDays: [day(12, 25)]),
            IconOccurrence(.kwanzaa, day(12, 26), days: 7),
            IconOccurrence(.easter, western(year)),
            IconOccurrence(.easter, orthodox(year)),
            IconOccurrence(.thanksgiving, region == "CA" ? weekday(2, 2, inMonth: 10, year) : weekday(5, 4, inMonth: 11, year)),
        ]
        if southern {
            all += [
                IconOccurrence(.autumn, day(3, 20), days: 7),
                IconOccurrence(.winter, day(6, 21), days: 7),
                IconOccurrence(.spring, day(9, 22), days: 7),
                IconOccurrence(.summer, day(12, 14), days: 7),
            ]
        } else {
            all += [
                IconOccurrence(.spring, day(3, 20), days: 7),
                IconOccurrence(.summer, day(5, 25), days: 7),
                IconOccurrence(.autumn, day(9, 22), days: 7),
                IconOccurrence(.winter, day(12, 21), days: 7),
            ]
        }

        let hebrew = calendar(.hebrew, "Asia/Jerusalem")
        if let passover = convert(hebrew, DateComponents(year: year + 3760, month: 8, day: 15)) {
            all.append(IconOccurrence(.passover, passover, days: 8))
        }
        if let rosh = convert(hebrew, DateComponents(year: year + 3761, month: 1, day: 1)) {
            all.append(IconOccurrence(.roshHashanah, rosh, days: 2))
        }
        if let eve = convert(hebrew, DateComponents(year: year + 3761, month: 3, day: 24)) {
            all.append(IconOccurrence(.hanukkah, eve, days: 9))
        }

        let chinese = calendar(.chinese, "Asia/Shanghai")
        let cycle = chinese.dateComponents([.era, .year], from: CalendarDay(year: year, month: 6, day: 1).start(in: chinese))
        if let newYear = convert(chinese, DateComponents(era: cycle.era, year: cycle.year, month: 1, day: 1)) {
            all.append(IconOccurrence(.lunarNewYear, newYear))
        }
        if let midAutumn = convert(chinese, DateComponents(era: cycle.era, year: cycle.year, month: 8, day: 15)) {
            all.append(IconOccurrence(.midAutumn, midAutumn))
        }

        let islamic = calendar(.islamicUmmAlQura, "Asia/Riyadh")
        let first = islamic.component(.year, from: CalendarDay(year: year, month: 1, day: 1).start(in: islamic))
        for hijri in first...first + 1 {
            if let ramadan = convert(islamic, DateComponents(year: hijri, month: 9, day: 1)),
               let fitr = convert(islamic, DateComponents(year: hijri, month: 10, day: 1)) {
                all.append(IconOccurrence(.ramadan, ramadan, days: ramadan.days(to: fitr)))
                all.append(IconOccurrence(.eidAlFitr, fitr, days: 2))
            }
            if let adha = convert(islamic, DateComponents(year: hijri, month: 12, day: 10)) {
                all.append(IconOccurrence(.eidAlAdha, adha, days: 2))
            }
        }

        if let nowruz = convert(calendar(.persian, "Asia/Tehran"), DateComponents(year: year - 621, month: 1, day: 1)) {
            all.append(IconOccurrence(.nowruz, nowruz))
        }

        for (icon, table) in [(SeasonalIcon.holi, holi), (.diwali, diwali), (.vesak, vesak)] {
            if let (month, date) = table[year] {
                all.append(IconOccurrence(icon, day(month, date)))
            }
        }
        return all.filter { $0.start.year == year }
    }

    // The Hindu and Buddhist dates follow local lunar calendars that Foundation doesn't have
    static let holi: [Int: (Int, Int)] = [2026: (3, 4), 2027: (3, 22), 2028: (3, 11), 2029: (3, 1), 2030: (3, 20)]
    static let diwali: [Int: (Int, Int)] = [2026: (11, 8), 2027: (10, 29), 2028: (10, 17), 2029: (11, 5), 2030: (10, 26)]
    static let vesak: [Int: (Int, Int)] = [2026: (5, 1), 2027: (5, 20), 2028: (5, 9), 2030: (5, 17)]

    private static func calendar(_ identifier: Calendar.Identifier, _ zone: String) -> Calendar {
        var calendar = Calendar(identifier: identifier)
        calendar.timeZone = TimeZone(identifier: zone) ?? .gmt
        return calendar
    }

    private static func convert(_ calendar: Calendar, _ components: DateComponents) -> CalendarDay? {
        calendar.date(from: components).map { CalendarDay($0, calendar: calendar) }
    }

    static func weekday(_ weekday: Int, _ nth: Int, inMonth month: Int, _ year: Int) -> CalendarDay {
        let first = CalendarDay(year: year, month: month, day: 1)
        let offset = (weekday - first.weekday + 7) % 7
        return first.adding(days: offset + (nth - 1) * 7)
    }

    /// Western Easter
    static func western(_ year: Int) -> CalendarDay {
        let a = year % 19, b = year / 100, c = year % 100
        let d = b / 4, e = b % 4, f = (b + 8) / 25, g = (b - f + 1) / 3
        let h = (19 * a + b - d - g + 15) % 30
        let i = c / 4, k = c % 4
        let l = (32 + 2 * e + 2 * i - h - k) % 7
        let m = (a + 11 * h + 22 * l) / 451
        let month = (h + l - 7 * m + 114) / 31
        let day = (h + l - 7 * m + 114) % 31 + 1
        return CalendarDay(year: year, month: month, day: day)
    }

    /// Orthodox Easter
    static func orthodox(_ year: Int) -> CalendarDay {
        let a = year % 4, b = year % 7, c = year % 19
        let d = (19 * c + 15) % 30
        let e = (2 * a + 4 * b - d + 34) % 7
        let month = (d + e + 114) / 31
        let day = (d + e + 114) % 31 + 1
        return CalendarDay(year: year, month: month, day: day).adding(days: 13)
    }
}

/// Settings → View → App Icons, in UserDefaults
public struct AppIconOptions: Codable, Hashable, Sendable {
    public enum Hemisphere: String, Codable, CaseIterable, Sendable {
        case automatic, northern, southern

        public var title: String {
            switch self {
            case .automatic: String(localized: "Automatic")
            case .northern: String(localized: "Northern")
            case .southern: String(localized: "Southern")
            }
        }
    }

    public var enabled: Set<SeasonalIcon> = []
    public var base: SeasonalIcon?
    public var hemisphere: Hemisphere = .automatic

    public init(enabled: Set<SeasonalIcon> = [], base: SeasonalIcon? = nil, hemisphere: Hemisphere = .automatic) {
        self.enabled = enabled
        self.base = base
        self.hemisphere = hemisphere
    }

    public static let standard = AppIconOptions()

    public func isSouthern(region: String?) -> Bool {
        switch hemisphere {
        case .northern: false
        case .southern: true
        case .automatic: region.map { SeasonalCalendar.southernRegions.contains($0.uppercased()) } ?? false
        }
    }

    public func icon(on day: CalendarDay, region: String?) -> SeasonalIcon? {
        SeasonalCalendar.icon(on: day, enabled: enabled, southern: isSouthern(region: region), region: region) ?? base
    }

    public func assetName(on day: CalendarDay, region: String?) -> String? {
        icon(on: day, region: region)?.assetName(southern: isSouthern(region: region))
    }

    enum CodingKeys: String, CodingKey { case enabled, base, hemisphere }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let names = (try? container.decode([String].self, forKey: .enabled)) ?? []
        enabled = Set(names.compactMap(SeasonalIcon.init(rawValue:)))
        base = (try? container.decode(String.self, forKey: .base)).flatMap(SeasonalIcon.init(rawValue:))
        hemisphere = (try? container.decode(Hemisphere.self, forKey: .hemisphere)) ?? .automatic
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(SeasonalIcon.allCases.filter(enabled.contains).map(\.rawValue), forKey: .enabled)
        try container.encodeIfPresent(base?.rawValue, forKey: .base)
        try container.encode(hemisphere, forKey: .hemisphere)
    }
}
