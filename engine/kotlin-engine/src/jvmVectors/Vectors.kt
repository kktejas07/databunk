package com.axiss.migration.engine.vectors

import com.axiss.migration.engine.*
import com.axiss.migration.engine.jvm.*
import java.security.MessageDigest
import java.util.Base64
import javax.crypto.Cipher
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec

fun hex(b: ByteArray) = b.toHex()
fun unhex(s: String) = ByteArray(s.length / 2) { s.substring(it * 2, it * 2 + 2).toInt(16).toByte() }

/** Prints fixed test vectors as JSON. Any other implementation (the iPhone app) must reproduce every value. */
fun main() {
    val privA = ByteArray(32) { (it + 1).toByte() }
    val privB = ByteArray(32) { (0xA0 + it).toByte() }
    val a = SessionKeyPair.fromRawPrivateKey(privA)
    val b = SessionKeyPair.fromRawPrivateKey(privB)
    val pairingId = "0123456789abcdef0123456789abcdef"
    val keyA = a.deriveSessionKey(b.publicKeyBase64, pairingId)
    val keyB = b.deriveSessionKey(a.publicKeyBase64, pairingId)
    check(keyA.contentEquals(keyB)) { "sides disagree" }

    val fileId = "f0"; val index = 3
    val plain = ByteArray(40) { (it * 7).toByte() }
    val aad = chunkAad(fileId, index)
    val nonce = ByteArray(12) { (0x30 + it).toByte() }
    val cipher = Cipher.getInstance("AES/GCM/NoPadding")
    cipher.init(Cipher.ENCRYPT_MODE, SecretKeySpec(keyA, "AES"), GCMParameterSpec(128, nonce)); cipher.updateAAD(aad)
    val sealed = nonce + cipher.doFinal(plain)
    check(AesGcmChunkCrypto(keyA).decrypt(sealed, aad).contentEquals(plain)) { "engine cannot open the vector" }
    val plainHash = JvmSha256.sha256Hex(plain)

    val meta = FileMeta("/DCIM/IMG_0001.jpg", 123456789012L).encode()
    val metaSealed = nonce + Cipher.getInstance("AES/GCM/NoPadding").also {
        it.init(Cipher.ENCRYPT_MODE, SecretKeySpec(keyA, "AES"), GCMParameterSpec(128, nonce)); it.updateAAD(metaAad(fileId))
    }.doFinal(meta)
    check(AesGcmChunkCrypto(keyA).decrypt(metaSealed, metaAad(fileId)).contentEquals(meta))

    val frames = linkedMapOf(
        "file_start" to FrameCodec.encode(Frame.FileStart(fileId, metaSealed)),
        "chunk" to FrameCodec.encode(Frame.Chunk(fileId, index, plainHash, sealed)),
        "file_end" to FrameCodec.encode(Frame.FileEnd(fileId)),
    )
    val replies = linkedMapOf(
        "ack" to FrameCodec.encodeReply(Reply.Ack),
        "reject_retryable" to FrameCodec.encodeReply(Reply.Reject("chunk hash mismatch", true)),
        "result_verified" to FrameCodec.encodeReply(Reply.FileResult(FileOutcome.VERIFIED)),
        "result_retry" to FrameCodec.encodeReply(Reply.FileResult(FileOutcome.RETRY)),
        "result_failed" to FrameCodec.encodeReply(Reply.FileResult(FileOutcome.FAILED)),
    )
    fun q(s: String) = "\"$s\""
    val out = StringBuilder("{\n")
    fun kv(k: String, v: String, last: Boolean = false) { out.append("  ${q(k)}: ${q(v)}${if (last) "" else ","}\n") }
    kv("priv_a_raw_hex", hex(privA)); kv("priv_b_raw_hex", hex(privB))
    kv("pub_a_spki_base64", a.publicKeyBase64); kv("pub_b_spki_base64", b.publicKeyBase64)
    kv("pairing_id", pairingId); kv("session_key_hex", hex(keyA)); kv("confirmation_code", SessionKeyPair.confirmationCode(keyA))
    kv("chunk_file_id", fileId); kv("chunk_index", index.toString()); kv("chunk_plain_hex", hex(plain)); kv("chunk_plain_sha256", plainHash)
    kv("chunk_aad_hex", hex(aad)); kv("nonce_hex", hex(nonce)); kv("chunk_sealed_hex", hex(sealed))
    kv("meta_plain_hex", hex(meta)); kv("meta_aad_hex", hex(metaAad(fileId))); kv("meta_sealed_hex", hex(metaSealed))
    for ((k, v) in frames) kv("frame_$k", hex(v))
    for ((k, v) in replies) kv("reply_$k", hex(v), last = k == replies.keys.last())
    out.append("}\n")
    println(out)
}
