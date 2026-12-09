// UNVERIFIED: not compiled. Swift port of the Kotlin Receiver (tested). The iPhone as the destination.
import CryptoKit
import Foundation

public enum SafePath {
    /// Maps a manifest path such as /DCIM/a.jpg to a file under `root`. Throws for anything that would escape it.
    public static func resolve(root: URL, path: String) throws -> URL {
        if path.contains("\0") { throw TransferError.rejected("unsafe path") }
        let parts = path.replacingOccurrences(of: "\\", with: "/").split(separator: "/").map(String.init).filter { $0 != "." }
        if parts.isEmpty || parts.contains("..") { throw TransferError.rejected("unsafe path") }
        let base = root.resolvingSymlinksInPath().standardizedFileURL
        var target = base; for p in parts { target.appendPathComponent(p) }
        // Resolve what exists so a planted symlink cannot lead outside the folder.
        let real = target.deletingLastPathComponent().resolvingSymlinksInPath().appendingPathComponent(target.lastPathComponent)
        guard real.standardizedFileURL.path.hasPrefix(base.path + "/") else { throw TransferError.rejected("unsafe path") }
        return real
    }
}

public final class Receiver: Peer {
    private struct Open { let handle: FileHandle; let size: Int64 }
    private let jobId: String, control: ControlPlane, crypto: ChunkCrypto, root: URL, chunkSize: Int
    private var open: [String: Open] = [:]

    public init(jobId: String, control: ControlPlane, crypto: ChunkCrypto, root: URL, chunkSize: Int) {
        self.jobId = jobId; self.control = control; self.crypto = crypto; self.root = root; self.chunkSize = chunkSize
    }

    public func close() { open.values.forEach { try? $0.handle.close() }; open.removeAll() }

    public func handle(_ frame: Frame) async throws -> Reply {
        do {
            switch frame {
            case let .fileStart(id, sealed): return try start(id, sealed)
            case let .chunk(id, index, hash, sealed): return try await chunk(id, index, hash, sealed)
            case let .fileEnd(id): return try await end(id)
            }
        } catch is TransferError { return .reject(reason: "cannot write", retryable: false) }
        catch { return .reject(reason: "backend unreachable", retryable: true) }   // chunk is on disk but not acknowledged: the sender resends
    }

    private func start(_ id: String, _ sealed: Data) throws -> Reply {
        guard let plain = try? crypto.decrypt(sealed, aad: metaAad(fileId: id)), plain.count >= 12 else { return .reject(reason: "file details could not be opened", retryable: false) }
        var r = ByteReader(plain)
        guard let size = try? r.i64(), let path = try? r.str() else { return .reject(reason: "file details are malformed", retryable: false) }
        guard size >= 0 else { return .reject(reason: "file details are malformed", retryable: false) }
        guard let url = try? SafePath.resolve(root: root, path: path) else { return .reject(reason: "unsafe path refused", retryable: false) }
        try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        if !FileManager.default.fileExists(atPath: url.path) { FileManager.default.createFile(atPath: url.path, contents: nil) }
        open[id]?.handle.closeFile()
        let h = try FileHandle(forUpdating: url)
        if try h.seekToEnd() != UInt64(size) { try h.truncate(atOffset: UInt64(size)) }   // keep chunks already written; only fix the length
        open[id] = Open(handle: h, size: size)
        return .ack
    }

    private func chunk(_ id: String, _ index: Int, _ hash: String, _ sealed: Data) async throws -> Reply {
        guard let f = open[id] else { return .reject(reason: "file was not announced", retryable: false) }
        let count = f.size == 0 ? 0 : Int((f.size + Int64(chunkSize) - 1) / Int64(chunkSize))
        guard index >= 0, index < count else { return .reject(reason: "chunk index out of range", retryable: false) }
        guard let plain = try? crypto.decrypt(sealed, aad: chunkAad(fileId: id, index: index)) else { return .reject(reason: "chunk could not be opened", retryable: true) }
        guard plain.count == Int(min(Int64(chunkSize), f.size - Int64(index) * Int64(chunkSize))) else { return .reject(reason: "wrong chunk length", retryable: true) }
        guard sha256Hex(plain) == hash else { return .reject(reason: "chunk hash mismatch", retryable: true) }
        try f.handle.seek(toOffset: UInt64(index) * UInt64(chunkSize)); try f.handle.write(contentsOf: plain)
        try f.handle.synchronize()                                   // durable before the backend is told
        try await control.ackChunk(jobId: jobId, fileId: id, index: index)
        return .ack
    }

    private func end(_ id: String) async throws -> Reply {
        guard let f = open[id] else { return .reject(reason: "file was not announced", retryable: false) }
        var h = SHA256(); try f.handle.seek(toOffset: 0)
        while let d = try f.handle.read(upToCount: 1 << 20), !d.isEmpty { h.update(data: d) }
        let outcome = try await control.completeFile(jobId: jobId, fileId: id, targetSha256: h.finalize().map { String(format: "%02x", $0) }.joined())
        try? f.handle.close(); open[id] = nil
        return .fileResult(outcome)
    }
}
