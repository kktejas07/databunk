// UNVERIFIED: not compiled. Listens for the old phone on the same Wi-Fi. Needs NSLocalNetworkUsageDescription in Info.plist.
import Foundation
import Network

public final class TcpServer {
    private let listener: NWListener
    private let peer: Peer
    private let maxMessage = 64 * 1024 * 1024 + 4096
    public var onStatus: (String) -> Void = { _ in }

    public init(peer: Peer, port: UInt16) throws { self.peer = peer; listener = try NWListener(using: .tcp, on: NWEndpoint.Port(rawValue: port)!) }

    public func start() {
        listener.newConnectionHandler = { [self] c in
            c.start(queue: .global()); onStatus("connected")
            Task { await serve(c); c.cancel(); onStatus("ended") }
        }
        listener.start(queue: .global())
    }
    public func stop() { listener.cancel() }

    private func read(_ c: NWConnection, _ n: Int) async -> Data? {
        await withCheckedContinuation { (k: CheckedContinuation<Data?, Never>) in
            c.receive(minimumIncompleteLength: n, maximumLength: n) { d, _, _, e in k.resume(returning: (e == nil && d?.count == n) ? d : nil) }
        }
    }
    private func write(_ c: NWConnection, _ d: Data) async {
        await withCheckedContinuation { (k: CheckedContinuation<Void, Never>) in c.send(content: d, completion: .contentProcessed { _ in k.resume() }) }
    }

    private func serve(_ c: NWConnection) async {
        while let head = await read(c, 4) {
            let n = Int(Int32(bigEndian: head.withUnsafeBytes { $0.loadUnaligned(as: Int32.self) }))
            guard n >= 0, n <= maxMessage, let body = await read(c, n) else { return }     // oversized or cut short: drop this sender, keep listening
            guard let frame = try? Frame.decode(body), let reply = try? await peer.handle(frame) else { return }
            var len = Int32(reply.encode().count).bigEndian
            await write(c, Data(bytes: &len, count: 4) + reply.encode())
        }
    }
}
