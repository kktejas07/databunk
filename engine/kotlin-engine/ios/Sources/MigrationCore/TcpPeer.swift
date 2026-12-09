// UNVERIFIED: not compiled. Same link format as the Kotlin TcpPeer: 4-byte big-endian length, then the frame.
import Foundation
import Network

public final class TcpPeer: Peer {
    private let connection: NWConnection
    private let maxMessage = 64 * 1024 * 1024 + 4096

    public init(host: String, port: UInt16) { connection = NWConnection(host: NWEndpoint.Host(host), port: NWEndpoint.Port(rawValue: port)!, using: .tcp) }

    public func connect() async throws {
        try await withCheckedThrowingContinuation { (c: CheckedContinuation<Void, Error>) in
            var done = false
            connection.stateUpdateHandler = { state in
                guard !done else { return }
                switch state {
                case .ready: done = true; c.resume()
                case let .failed(e): done = true; c.resume(throwing: TransferError.connectionLost("\(e)"))
                case .cancelled: done = true; c.resume(throwing: TransferError.connectionLost("cancelled"))
                default: break
                }
            }
            connection.start(queue: .global())
        }
    }

    public func close() { connection.cancel() }

    private func send(_ data: Data) async throws {
        try await withCheckedThrowingContinuation { (c: CheckedContinuation<Void, Error>) in
            connection.send(content: data, completion: .contentProcessed { e in e.map { c.resume(throwing: TransferError.connectionLost("\($0)")) } ?? c.resume() })
        }
    }

    private func receive(_ n: Int) async throws -> Data {
        try await withCheckedThrowingContinuation { (c: CheckedContinuation<Data, Error>) in
            connection.receive(minimumIncompleteLength: n, maximumLength: n) { data, _, _, e in
                if let e = e { c.resume(throwing: TransferError.connectionLost("\(e)")) }
                else if let d = data, d.count == n { c.resume(returning: d) }
                else { c.resume(throwing: TransferError.connectionLost("link closed")) }
            }
        }
    }

    public func handle(_ frame: Frame) async throws -> Reply {
        let body = frame.encode()
        var len = Int32(body.count).bigEndian
        try await send(Data(bytes: &len, count: 4) + body)
        let n = Int(Int32(bigEndian: try await receive(4).withUnsafeBytes { $0.loadUnaligned(as: Int32.self) }))
        guard n >= 0, n <= maxMessage else { close(); throw TransferError.connectionLost("receiver sent a bad length") }
        do { return try Reply.decode(try await receive(n)) } catch { close(); throw TransferError.connectionLost("receiver sent something unreadable") }
    }
}
