import Foundation

/// If anything can be reached, from both macOS and the last check's status
public enum Connection: Hashable, Sendable {
    case online
    /// macOS has no network
    case offline
    /// There's a network, but the last check couldn't connect to anything (a VPN, a Wi-Fi sign-in page)
    case unreachable
}

/// When to try again after a check that didn't finish
enum Backoff {
    static let minutes = [2.0, 5, 15, 30, 60]
    /// After a network comes back, for its address and DNS
    static let settle: TimeInterval = 5

    /// `failures` in a row, 1 for the first. Never longer than the time between checks
    static func delay(after failures: Int, interval: TimeInterval) -> TimeInterval {
        min(minutes[min(max(failures, 1), minutes.count) - 1] * 60, interval)
    }
}
