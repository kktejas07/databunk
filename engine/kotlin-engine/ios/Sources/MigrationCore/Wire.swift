// UNVERIFIED: not compiled. Must reproduce ios/TestVectors/vectors.json exactly (see Tests).
import Foundation

public enum WireError: Error { case truncated, trailingBytes, unknownType, badUtf8 }

struct ByteWriter {
    private(set) var data = Data()
    mutating func u8(_ v: UInt8) { data.append(v) }
    mutating func i32(_ v: Int32) { withUnsafeBytes(of: v.bigEndian) { data.append(contentsOf: $0) } }
    mutating func i64(_ v: Int64) { withUnsafeBytes(of: v.bigEndian) { data.append(contentsOf: $0) } }
    mutating func bytes(_ b: Data) { i32(Int32(b.count)); data.append(b) }
    mutating func str(_ s: String) { bytes(Data(s.utf8)) }
}

struct ByteReader {
    private let data: Data
    private var pos: Int
    init(_ d: Data) { data = d; pos = d.startIndex }
    private func need(_ n: Int) throws { if n < 0 || n > data.endIndex - pos { throw WireError.truncated } }
    mutating func u8() throws -> UInt8 { try need(1); defer { pos += 1 }; return data[pos] }
    mutating func i32() throws -> Int32 {
        try need(4); var v: UInt32 = 0
        for _ in 0..<4 { v = (v << 8) | UInt32(data[pos]); pos += 1 }
        return Int32(bitPattern: v)
    }
    mutating func i64() throws -> Int64 { let hi = try i32(), lo = try i32(); return Int64(hi) << 32 | Int64(UInt32(bitPattern: lo)) }
    mutating func bytes() throws -> Data { let n = Int(try i32()); try need(n); defer { pos += n }; return data.subdata(in: pos..<pos + n) }
    mutating func str() throws -> String { guard let s = String(data: try bytes(), encoding: .utf8) else { throw WireError.badUtf8 }; return s }
    func finish() throws { if pos != data.endIndex { throw WireError.trailingBytes } }
}

public enum Frame {
    case fileStart(fileId: String, sealedMeta: Data)
    case chunk(fileId: String, index: Int, plainSha256: String, sealedData: Data)
    case fileEnd(fileId: String)

    public func encode() -> Data {
        var w = ByteWriter()
        switch self {
        case let .fileStart(id, meta): w.u8(1); w.str(id); w.bytes(meta)
        case let .chunk(id, index, hash, sealed): w.u8(2); w.str(id); w.i32(Int32(index)); w.str(hash); w.bytes(sealed)
        case let .fileEnd(id): w.u8(3); w.str(id)
        }
        return w.data
    }
}

extension Frame {
    public static func decode(_ d: Data) throws -> Frame {
        var r = ByteReader(d); let f: Frame
        switch try r.u8() {
        case 1: f = .fileStart(fileId: try r.str(), sealedMeta: try r.bytes())
        case 2: f = .chunk(fileId: try r.str(), index: Int(try r.i32()), plainSha256: try r.str(), sealedData: try r.bytes())
        case 3: f = .fileEnd(fileId: try r.str())
        default: throw WireError.unknownType
        }
        try r.finish(); return f
    }
}

public enum FileOutcome: UInt8 { case verified = 0, retry = 1, failed = 2 }

public enum Reply: Equatable {
    case ack
    case reject(reason: String, retryable: Bool)
    case fileResult(FileOutcome)

    public func encode() -> Data {
        var w = ByteWriter()
        switch self {
        case .ack: w.u8(1)
        case let .reject(reason, retryable): w.u8(2); w.str(reason); w.u8(retryable ? 1 : 0)
        case let .fileResult(o): w.u8(3); w.u8(o.rawValue)
        }
        return w.data
    }

    public static func decode(_ d: Data) throws -> Reply {
        var r = ByteReader(d)
        let reply: Reply
        switch try r.u8() {
        case 1: reply = .ack
        case 2: reply = .reject(reason: try r.str(), retryable: try r.u8() == 1)
        case 3: guard let o = FileOutcome(rawValue: try r.u8()) else { throw WireError.unknownType }; reply = .fileResult(o)
        default: throw WireError.unknownType
        }
        try r.finish()
        return reply
    }
}

/// File name and size, sealed inside the FileStart frame.
public struct FileMeta {
    public let path: String, size: Int64
    public init(path: String, size: Int64) { self.path = path; self.size = size }
    public func encode() -> Data { var w = ByteWriter(); w.i64(size); w.str(path); return w.data }
}

/// Associated data that binds a sealed chunk to its file and position.
public func chunkAad(fileId: String, index: Int) -> Data { var w = ByteWriter(); w.str("chunk"); w.str(fileId); w.i32(Int32(index)); return w.data }
public func metaAad(fileId: String) -> Data { var w = ByteWriter(); w.str("meta"); w.str(fileId); return w.data }
