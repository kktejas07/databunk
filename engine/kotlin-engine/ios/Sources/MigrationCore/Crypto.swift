// UNVERIFIED: not compiled. Uses CryptoKit (iOS 13+/macOS 10.15+).
import CryptoKit
import Foundation

public enum CryptoError: Error { case badPeerKey, tooShort, authenticationFailed }

/// AES-256-GCM. A sealed chunk is nonce(12) || ciphertext || tag(16), which is CryptoKit's `combined` form.
public struct ChunkCrypto {
    private let key: SymmetricKey
    public init(keyData: Data) { precondition(keyData.count == 32); key = SymmetricKey(data: keyData) }

    public func encrypt(_ plain: Data, aad: Data, nonce: Data? = nil) throws -> Data {
        let n = try nonce.map { try AES.GCM.Nonce(data: $0) } ?? AES.GCM.Nonce()
        return try AES.GCM.seal(plain, using: key, nonce: n, authenticating: aad).combined!
    }

    public func decrypt(_ sealed: Data, aad: Data) throws -> Data {
        guard sealed.count >= 12 + 16 else { throw CryptoError.tooShort }
        do { return try AES.GCM.open(try AES.GCM.SealedBox(combined: sealed), using: key, authenticating: aad) }
        catch { throw CryptoError.authenticationFailed }
    }
}

/// X25519 pairing keys. The backend carries base64(SPKI prefix + 32 raw public key bytes), the same text the Android app sends.
public struct SessionKeyPair {
    static let spkiPrefix = Data([0x30, 0x2a, 0x30, 0x05, 0x06, 0x03, 0x2b, 0x65, 0x6e, 0x03, 0x21, 0x00])
    private let priv: Curve25519.KeyAgreement.PrivateKey

    public init() { priv = Curve25519.KeyAgreement.PrivateKey() }
    public init(rawPrivateKey: Data) throws { priv = try Curve25519.KeyAgreement.PrivateKey(rawRepresentation: rawPrivateKey) }
    /// Keep this in the Keychain (kSecAttrAccessibleWhenUnlockedThisDeviceOnly), never in the backend.
    public var rawPrivateKey: Data { priv.rawRepresentation }
    public var publicKeyBase64: String { (Self.spkiPrefix + priv.publicKey.rawRepresentation).base64EncodedString() }

    /// X25519 shared secret, then HKDF-SHA256 with a 32-byte zero salt and the context below. Must equal the Android result.
    public func deriveSessionKey(peerPublicKeyBase64: String, pairingId: String) throws -> Data {
        guard let spki = Data(base64Encoded: peerPublicKeyBase64), spki.count == 44, spki.prefix(12) == Self.spkiPrefix,
              let peer = try? Curve25519.KeyAgreement.PublicKey(rawRepresentation: spki.suffix(32)) else { throw CryptoError.badPeerKey }
        let shared = try priv.sharedSecretFromKeyAgreement(with: peer)
        let keys = [publicKeyBase64, peerPublicKeyBase64].sorted { Array($0.utf8).lexicographicallyPrecedes(Array($1.utf8)) }
        let info = Data("axiss-migration-v1|\(pairingId)|\(keys[0])|\(keys[1])".utf8)
        let derived = shared.hkdfDerivedSymmetricKey(using: SHA256.self, salt: Data(count: 32), sharedInfo: info, outputByteCount: 32)
        return derived.withUnsafeBytes { Data($0) }
    }

    /// Six digits both people compare on screen before sending.
    public static func confirmationCode(sessionKey: Data) -> String {
        let d = Array(SHA256.hash(data: Data("axiss-confirm-v1".utf8) + sessionKey))
        let n = (UInt32(d[0]) << 24 | UInt32(d[1]) << 16 | UInt32(d[2]) << 8 | UInt32(d[3])) % 1_000_000
        return String(format: "%06u", n)
    }
}

public func sha256Hex(_ data: Data) -> String { SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined() }
