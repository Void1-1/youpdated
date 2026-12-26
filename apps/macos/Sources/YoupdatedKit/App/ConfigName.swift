import Foundation

/// A config's name
public struct ConfigName: Hashable, Sendable, Codable, Comparable {
    public let value: String

    /// The config named `default`, which isn't always the default one
    public static let `default` = ConfigName(checked: "default")
    static let maxLength = 32

    private init(checked value: String) {
        self.value = value
    }

    /// The same rules as `check_name` in youpdated/configs.py
    public init?(_ typed: String) {
        let name = typed.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard let first = name.utf8.first, Self.isLetterOrDigit(first), name.utf8.count <= Self.maxLength,
              name.utf8.allSatisfy({ Self.isLetterOrDigit($0) || $0 == UInt8(ascii: "-") || $0 == UInt8(ascii: "_") })
        else { return nil }
        value = name
    }

    public init?(path: String) {
        let url = URL(filePath: path)
        guard url.pathExtension == "yaml", url.deletingLastPathComponent().lastPathComponent == "configs" else { return nil }
        self.init(url.deletingPathExtension().lastPathComponent)
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        let raw = try container.decode(String.self)
        guard let name = ConfigName(raw) else {
            throw DecodingError.dataCorruptedError(in: container, debugDescription: "\(raw) is not a config name")
        }
        self = name
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        try container.encode(value)
    }

    public var display: String { value.prefix(1).uppercased() + value.dropFirst() }

    /// `default` first, then by name, as in `configs.list`
    public static func < (left: ConfigName, right: ConfigName) -> Bool {
        if left == right { return false }
        if left == .default || right == .default { return left == .default }
        return left.value < right.value
    }

    private static func isLetterOrDigit(_ byte: UInt8) -> Bool {
        (UInt8(ascii: "a")...UInt8(ascii: "z")).contains(byte) || (UInt8(ascii: "0")...UInt8(ascii: "9")).contains(byte)
    }
}
