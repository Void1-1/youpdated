import Foundation
import Network

/// What macOS knows about the network
@MainActor
final class NetworkMonitor {
    private let monitor = NWPathMonitor()
    private var last: NWPath?

    /// `changed` is called with the first state, then for each change
    func start(_ changed: @escaping @MainActor (_ available: Bool) -> Void) {
        monitor.pathUpdateHandler = { [weak self] path in
            Task { @MainActor in
                guard let self, path != self.last else { return }
                self.last = path
                // `requiresConnection` is a VPN or modem that connects once something is sent
                changed(path.status != .unsatisfied)
            }
        }
        monitor.start(queue: .main)
    }
}
