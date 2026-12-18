import Foundation

/// The people who made Youpdated
/// apps/shared/contributors.json for the list
public enum Contributors {
    public struct Person: Codable, Hashable, Sendable, Identifiable {
        public var name: String
        public var github: String
        public var role: String

        public var id: String { github }
        public var profile: URL { URL(string: "https://github.com/\(github)")! }
    }

    public static let all: [Person] = [
        Person(name: "Void", github: "Void1-1", role: "Creator and maintainer"),
    ]
}

/// Links the welcome window and About give
public enum Links {
    public static let repository = URL(string: "https://github.com/Void1-1/youpdated")!
    public static let docs = URL(string: "https://void1-1.github.io/youpdated/")!
    public static let macApp = URL(string: "https://void1-1.github.io/youpdated/macos-app/")!
    public static let configuration = URL(string: "https://void1-1.github.io/youpdated/configuration/")!
    public static let privacy = URL(string: "https://void1-1.github.io/youpdated/privacy/")!
    public static let troubleshooting = URL(string: "https://void1-1.github.io/youpdated/troubleshooting/")!
}

/// An app release's notes for the update and What's New windows
public enum ReleaseNotes {
    public static func blocks(_ notes: String?) -> [NoteBlock] {
        Notes.blocks(notes).filter { !isChecksum($0) }
    }

    static func isChecksum(_ block: NoteBlock) -> Bool {
        let plain = Notes.plainText(block.text)
        return plain.hasPrefix("SHA-256 of ") || plain.hasPrefix("SHA256 of ")
    }
}
