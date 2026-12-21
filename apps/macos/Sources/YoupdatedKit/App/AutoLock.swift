import Foundation

/// Settings → Privacy. Kept in UserDefaults
public struct AutoLock: Codable, Hashable, Sendable {
    /// When the screen locks
    public var onScreenLock: Bool
    /// After this many minutes without input to the Mac
    public var idleMinutes: Int

    public static let defaultIdleMinutes = 3 * 24 * 60
    public static let standard = AutoLock()

    /// In minutes
    public static let idleChoices = [0, 15, 60, 8 * 60, 24 * 60, 3 * 24 * 60, 7 * 24 * 60]

    public init(onScreenLock: Bool = false, idleMinutes: Int = AutoLock.defaultIdleMinutes) {
        self.onScreenLock = onScreenLock
        self.idleMinutes = idleMinutes
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        onScreenLock = try container.decodeIfPresent(Bool.self, forKey: .onScreenLock) ?? false
        idleMinutes = try container.decodeIfPresent(Int.self, forKey: .idleMinutes) ?? Self.defaultIdleMinutes
    }

    public static func label(minutes: Int) -> String {
        guard minutes > 0 else { return String(localized: "Never") }
        let formatter = DateComponentsFormatter()
        formatter.unitsStyle = .full
        formatter.allowedUnits = minutes % (24 * 60) == 0 ? [.day] : minutes % 60 == 0 ? [.hour] : [.minute]
        return formatter.string(from: TimeInterval(minutes * 60)) ?? "\(minutes)"
    }
}

/// When the Mac has gone unused long enough to lock
public struct IdleWatch: Sendable {
    private var lastInput: Date?
    private var asleepSince: Date?

    public init() {}

    /// `idle`: system's seconds since last input
    public mutating func look(now: Date, idle: TimeInterval, limit: TimeInterval) -> Bool {
        let input = now.addingTimeInterval(-idle)
        if let asleepSince {
            guard input > asleepSince else { return false }
            if woke(now: now, limit: limit) { return true }
        }
        return seen(input, now: now, limit: limit)
    }

    /// Before the Mac sleeps
    public mutating func sleeping(now: Date, idle: TimeInterval) {
        lastInput = max(lastInput ?? .distantPast, now.addingTimeInterval(-idle))
        asleepSince = now
    }

    /// After the Mac wakes
    public mutating func woke(now: Date, limit: TimeInterval) -> Bool {
        guard asleepSince != nil else { return false }
        asleepSince = nil
        guard let lastInput, now.timeIntervalSince(lastInput) >= limit else { return false }
        self.lastInput = nil
        return true
    }

    private mutating func seen(_ input: Date, now: Date, limit: TimeInterval) -> Bool {
        let latest = max(lastInput ?? input, input)
        guard now.timeIntervalSince(latest) >= limit else {
            lastInput = latest
            return false
        }
        lastInput = nil
        return true
    }
}
