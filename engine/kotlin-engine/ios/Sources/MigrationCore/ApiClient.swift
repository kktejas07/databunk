// UNVERIFIED: not compiled. URLSession client for the backend; mirrors the Android HttpControlPlane and the tested JVM client.
import Foundation

public struct PairingInfo { public let pairingId: String; public let status: String; public let sourcePublicKey: String?; public let targetPublicKey: String?; public let targetDeviceId: String?; public let expired: Bool }
public struct ShareResult { public let link: String; public let pin: String?; public let expiresAt: String }
public struct ManifestEntry { public let path: String; public let size: Int64; public let sha256: String; public let mime: String?; public let modified: Date? }

public final class ApiClient: ControlPlane {
    private let base: URL
    private var token = ""
    private let session = URLSession(configuration: .ephemeral)   // no cookies, no disk cache of responses
    public init(base: URL) { self.base = base }

    @discardableResult
    private func call(_ method: String, _ path: String, _ body: [String: Any]? = nil, auth: Bool = true) async throws -> [String: Any] {
        var req = URLRequest(url: URL(string: base.absoluteString + path)!); req.httpMethod = method; req.timeoutInterval = 30
        if auth { req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        if let body = body { req.setValue("application/json", forHTTPHeaderField: "Content-Type"); req.httpBody = try JSONSerialization.data(withJSONObject: body) }
        let (data, resp) = try await session.data(for: req)
        guard let code = (resp as? HTTPURLResponse)?.statusCode, (200..<300).contains(code) else { throw TransferError.rejected("backend said \((resp as? HTTPURLResponse)?.statusCode ?? 0)") }
        return (try? JSONSerialization.jsonObject(with: data) as? [String: Any]) ?? [:]
    }

    public func login(email: String, password: String) async throws { token = try await call("POST", "/auth/login", ["email": email, "password": password], auth: false)["access_token"] as? String ?? "" }
    public var accessToken: String { token }
    public func registerDevice(name: String, free: Int64, total: Int64) async throws -> String {
        try await call("POST", "/devices", ["name": name, "platform": "ios", "storage_total": total, "storage_free": free])["id"] as! String }
    public func createJob(source: String, target: String, transport: String) async throws -> String {
        try await call("POST", "/jobs", ["source_device_id": source, "target_type": "device", "target_device_id": target, "transport": transport, "chunk_size": 8 * 1024 * 1024])["id"] as! String }

    public func uploadManifest(jobId: String, entries: [ManifestEntry], final: Bool) async throws {
        let iso = ISO8601DateFormatter()
        let files: [[String: Any]] = entries.map { e in
            var d: [String: Any] = ["path": e.path, "size": e.size, "sha256": e.sha256]
            if let m = e.mime { d["mime"] = m }; if let t = e.modified { d["modified_at"] = iso.string(from: t) }
            return d }
        try await call("POST", "/jobs/\(jobId)/manifest", ["files": files, "final": final])
    }
    public func planSummary(jobId: String) async throws -> [String: Int] {
        let s = try await call("POST", "/jobs/\(jobId)/analyze")["summary"] as? [String: Any] ?? [:]
        var out: [String: Int] = [:]
        for k in ["transfer", "skip", "block", "pending_approval"] { if let o = s[k] as? [String: Any] { out[k] = o["files"] as? Int } }
        for k in ["duplicates", "near_duplicates", "stale", "large", "junk"] { out[k] = s[k] as? Int }
        return out
    }
    public func approveAndStart(jobId: String) async throws { try await call("POST", "/jobs/\(jobId)/approve"); try await call("POST", "/jobs/\(jobId)/start") }
    public func finish(jobId: String) async throws -> String { try await call("POST", "/jobs/\(jobId)/finish")["status"] as? String ?? "" }

    // pairing
    private func info(_ j: [String: Any]) -> PairingInfo {
        PairingInfo(pairingId: j["pairing_id"] as? String ?? "", status: j["status"] as? String ?? "claimed", sourcePublicKey: j["source_public_key"] as? String,
                    targetPublicKey: j["target_public_key"] as? String, targetDeviceId: j["target_device_id"] as? String, expired: j["expired"] as? Bool ?? false) }
    public func createPairing(sourceDeviceId: String, publicKey: String) async throws -> (id: String, code: String) {
        let j = try await call("POST", "/pairings", ["source_device_id": sourceDeviceId, "public_key": publicKey]); return (j["pairing_id"] as! String, j["code"] as! String) }
    public func claimPairing(code: String, targetDeviceId: String, publicKey: String) async throws -> PairingInfo {
        info(try await call("POST", "/pairings/claim", ["code": code, "target_device_id": targetDeviceId, "public_key": publicKey])) }
    public func getPairing(_ id: String) async throws -> PairingInfo { info(try await call("GET", "/pairings/\(id)")) }

    public func createShare(jobId: String, days: Int, requirePin: Bool) async throws -> ShareResult {
        let j = try await call("POST", "/jobs/\(jobId)/report/share", ["days": days, "require_pin": requirePin])
        let origin = "\(base.scheme!)://\(base.host!)" + (base.port.map { ":\($0)" } ?? "")
        return ShareResult(link: origin + (j["html_url"] as! String), pin: j["pin"] as? String, expiresAt: j["expires_at"] as? String ?? "")
    }

    // ControlPlane (used by Sender and Receiver)
    public func resume(jobId: String) async throws -> ResumeState {
        let j = try await call("GET", "/jobs/\(jobId)/resume?limit=500")
        let files = (j["files"] as? [[String: Any]] ?? []).map {
            ResumeFile(fileId: $0["file_id"] as! String, path: $0["path"] as! String, size: ($0["size"] as! NSNumber).int64Value, sha256: $0["sha256"] as! String,
                       chunkCount: $0["chunk_count"] as! Int, missing: $0["missing"] as? [Int] ?? []) }
        return ResumeState(status: j["status"] as? String ?? "", remainingFiles: j["remaining_files"] as? Int ?? 0, files: files)
    }
    public func ackChunk(jobId: String, fileId: String, index: Int) async throws { try await call("POST", "/jobs/\(jobId)/files/\(fileId)/chunks", ["index": index]) }
    public func completeFile(jobId: String, fileId: String, targetSha256: String) async throws -> FileOutcome {
        switch try await call("POST", "/jobs/\(jobId)/files/\(fileId)/complete", ["target_sha256": targetSha256])["state"] as? String { case "verified": return .verified; case "retry": return .retry; default: return .failed } }
    public func failFile(jobId: String, fileId: String, reason: String) async throws { try await call("POST", "/jobs/\(jobId)/files/\(fileId)/fail", ["reason": reason]) }
}

/// Private keys belong in the Keychain, readable only while the phone is unlocked and never copied to another device or backup.
public enum Keychain {
    public static func save(_ data: Data, account: String) throws {
        let q: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrAccount as String: account]
        SecItemDelete(q as CFDictionary)
        let status = SecItemAdd(q.merging([kSecValueData as String: data, kSecAttrAccessible as String: kSecAttrAccessibleWhenUnlockedThisDeviceOnly]) { $1 } as CFDictionary, nil)
        if status != errSecSuccess { throw TransferError.rejected("keychain \(status)") }
    }
    public static func load(account: String) -> Data? {
        var out: AnyObject?
        let q: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrAccount as String: account, kSecReturnData as String: true]
        return SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess ? out as? Data : nil
    }
}
