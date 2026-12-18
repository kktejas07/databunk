// UNVERIFIED: not run. Every value comes from vectors.json, which the Kotlin engine produced and an independent Python
// implementation reproduced (ios/TestVectors/verify_vectors.py). If these pass on a Mac, iPhone and Android interoperate.
import XCTest
@testable import MigrationCore

final class VectorTests: XCTestCase {
    private func vectors() throws -> [String: String] {
        let url = try XCTUnwrap(Bundle.module.url(forResource: "vectors", withExtension: "json"))
        return try JSONDecoder().decode([String: String].self, from: Data(contentsOf: url))
    }
    private func h(_ s: String) -> Data { Data(stride(from: 0, to: s.count, by: 2).map { UInt8(s[s.index(s.startIndex, offsetBy: $0)...s.index(s.startIndex, offsetBy: $0 + 1)], radix: 16)! }) }

    func testKeysAndSessionKeyMatchAndroid() throws {
        let v = try vectors()
        let a = try SessionKeyPair(rawPrivateKey: h(v["priv_a_raw_hex"]!)), b = try SessionKeyPair(rawPrivateKey: h(v["priv_b_raw_hex"]!))
        XCTAssertEqual(a.publicKeyBase64, v["pub_a_spki_base64"])
        XCTAssertEqual(b.publicKeyBase64, v["pub_b_spki_base64"])
        let ka = try a.deriveSessionKey(peerPublicKeyBase64: b.publicKeyBase64, pairingId: v["pairing_id"]!)
        let kb = try b.deriveSessionKey(peerPublicKeyBase64: a.publicKeyBase64, pairingId: v["pairing_id"]!)
        XCTAssertEqual(ka, kb)
        XCTAssertEqual(ka, h(v["session_key_hex"]!))
        XCTAssertEqual(SessionKeyPair.confirmationCode(sessionKey: ka), v["confirmation_code"])
    }

    func testSealedChunkAndMetaMatchAndroid() throws {
        let v = try vectors(); let key = h(v["session_key_hex"]!); let c = ChunkCrypto(keyData: key)
        let aad = chunkAad(fileId: "f0", index: 3)
        XCTAssertEqual(aad, h(v["chunk_aad_hex"]!)); XCTAssertEqual(metaAad(fileId: "f0"), h(v["meta_aad_hex"]!))
        let plain = h(v["chunk_plain_hex"]!)
        XCTAssertEqual(try c.encrypt(plain, aad: aad, nonce: h(v["nonce_hex"]!)), h(v["chunk_sealed_hex"]!))
        XCTAssertEqual(try c.decrypt(h(v["chunk_sealed_hex"]!), aad: aad), plain)
        XCTAssertEqual(sha256Hex(plain), v["chunk_plain_sha256"])
        XCTAssertEqual(FileMeta(path: "/DCIM/IMG_0001.jpg", size: 123456789012).encode(), h(v["meta_plain_hex"]!))
        XCTAssertEqual(try c.decrypt(h(v["meta_sealed_hex"]!), aad: metaAad(fileId: "f0")), h(v["meta_plain_hex"]!))
        XCTAssertThrowsError(try c.decrypt(h(v["chunk_sealed_hex"]!), aad: chunkAad(fileId: "f0", index: 4)))   // moved chunk is refused
    }

    func testFramesAndRepliesMatchAndroid() throws {
        let v = try vectors()
        XCTAssertEqual(Frame.fileStart(fileId: "f0", sealedMeta: h(v["meta_sealed_hex"]!)).encode(), h(v["frame_file_start"]!))
        XCTAssertEqual(Frame.chunk(fileId: "f0", index: 3, plainSha256: v["chunk_plain_sha256"]!, sealedData: h(v["chunk_sealed_hex"]!)).encode(), h(v["frame_chunk"]!))
        XCTAssertEqual(Frame.fileEnd(fileId: "f0").encode(), h(v["frame_file_end"]!))
        XCTAssertEqual(try Reply.decode(h(v["reply_ack"]!)), .ack)
        XCTAssertEqual(try Reply.decode(h(v["reply_reject_retryable"]!)), .reject(reason: "chunk hash mismatch", retryable: true))
        XCTAssertEqual(try Reply.decode(h(v["reply_result_verified"]!)), .fileResult(.verified))
        XCTAssertEqual(try Reply.decode(h(v["reply_result_retry"]!)), .fileResult(.retry))
        XCTAssertEqual(try Reply.decode(h(v["reply_result_failed"]!)), .fileResult(.failed))
        XCTAssertThrowsError(try Reply.decode(Data([1, 0])))      // trailing byte
        XCTAssertThrowsError(try Reply.decode(Data([2, 0, 0, 0, 99])))   // length longer than the data
    }
}
