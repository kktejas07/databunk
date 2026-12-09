// UNVERIFIED: not compiled. A Swift port of the Kotlin Sender (src/commonMain/.../Sender.kt), which is tested.
import Foundation

public struct ResumeFile { public let fileId: String, path: String; public let size: Int64; public let sha256: String; public let chunkCount: Int; public let missing: [Int] }
public struct ResumeState { public let status: String; public let remainingFiles: Int; public let files: [ResumeFile] }

public protocol ControlPlane {
    func resume(jobId: String) async throws -> ResumeState
    func failFile(jobId: String, fileId: String, reason: String) async throws
    func ackChunk(jobId: String, fileId: String, index: Int) async throws
    func completeFile(jobId: String, fileId: String, targetSha256: String) async throws -> FileOutcome
}
public protocol Peer { func handle(_ frame: Frame) async throws -> Reply }          // throws ConnectionLost when the link drops
public protocol FileSource { var size: Int64 { get }; func read(offset: Int64, length: Int) throws -> Data }
public protocol SourceResolver { func open(path: String) -> FileSource? }           // nil when the file is gone or cannot be read

public enum TransferError: Error { case gaveUp(String), rejected(String), unexpectedReply(String), connectionLost(String) }

public struct SendSummary { public var verified = 0, failed = 0, chunksSent = 0, bytesSent: Int64 = 0, rounds = 0 }

/// Runs on the old iPhone. Asks the backend which chunks are missing, sends only those, repeats until nothing is pending.
/// After a dropped link or an app restart, call run() again: the backend's record of acknowledged chunks decides where to continue.
public final class Sender {
    private let jobId: String, control: ControlPlane, peer: Peer, sources: SourceResolver, crypto: ChunkCrypto
    private let chunkSize: Int, maxChunkAttempts: Int, maxRounds: Int
    private var summary = SendSummary()

    public init(jobId: String, control: ControlPlane, peer: Peer, sources: SourceResolver, crypto: ChunkCrypto,
                chunkSize: Int, maxChunkAttempts: Int = 3, maxRounds: Int = 10) {
        self.jobId = jobId; self.control = control; self.peer = peer; self.sources = sources; self.crypto = crypto
        self.chunkSize = chunkSize; self.maxChunkAttempts = maxChunkAttempts; self.maxRounds = maxRounds
    }

    public func run() async throws -> SendSummary {
        while true {
            let state = try await control.resume(jobId: jobId)
            if state.files.isEmpty { return summary }
            summary.rounds += 1
            if summary.rounds > maxRounds { throw TransferError.gaveUp("\(state.remainingFiles) files still pending after \(maxRounds) rounds") }
            for f in state.files { try await send(f) }
        }
    }

    private func fail(_ f: ResumeFile, _ reason: String) async throws { try await control.failFile(jobId: jobId, fileId: f.fileId, reason: reason); summary.failed += 1 }

    private func send(_ f: ResumeFile) async throws {
        guard let source = sources.open(path: f.path) else { return try await fail(f, "file unreadable") }
        guard source.size == f.size else { return try await fail(f, "file changed since scan") }
        let meta = try crypto.encrypt(FileMeta(path: f.path, size: f.size).encode(), aad: metaAad(fileId: f.fileId))
        guard case .ack = try await peer.handle(.fileStart(fileId: f.fileId, sealedMeta: meta)) else { throw TransferError.rejected(f.path) }
        for index in f.missing {
            let length = Int(min(Int64(chunkSize), f.size - Int64(index) * Int64(chunkSize)))
            let plain: Data
            do { plain = try source.read(offset: Int64(index) * Int64(chunkSize), length: length) } catch { return try await fail(f, "read error") }
            let frame = Frame.chunk(fileId: f.fileId, index: index, plainSha256: sha256Hex(plain),
                                    sealedData: try crypto.encrypt(plain, aad: chunkAad(fileId: f.fileId, index: index)))
            var attempt = 0
            while true {
                let reply = try await peer.handle(frame)
                if case .ack = reply { summary.chunksSent += 1; summary.bytesSent += Int64(length); break }
                guard case let .reject(reason, retryable) = reply else { throw TransferError.unexpectedReply(f.path) }
                attempt += 1
                if !retryable || attempt >= maxChunkAttempts { throw TransferError.rejected("chunk \(index) of \(f.path): \(reason)") }
            }
        }
        guard case let .fileResult(outcome) = try await peer.handle(.fileEnd(fileId: f.fileId)) else { throw TransferError.unexpectedReply(f.path) }
        switch outcome { case .verified: summary.verified += 1; case .failed: summary.failed += 1; case .retry: break }   // retry: next round resends
    }
}
