package com.axiss.migration.engine.jvm

import com.axiss.migration.engine.ChunkCrypto
import com.axiss.migration.engine.CryptoException
import com.axiss.migration.engine.HashStream
import com.axiss.migration.engine.Hasher
import java.security.GeneralSecurityException
import java.security.KeyFactory
import java.security.KeyPair
import java.security.KeyPairGenerator
import java.security.MessageDigest
import java.security.SecureRandom
import java.security.spec.X509EncodedKeySpec
import java.util.Base64
import javax.crypto.Cipher
import javax.crypto.KeyAgreement
import javax.crypto.Mac
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec

object JvmSha256 : Hasher {
    override fun stream(): HashStream {
        val md = MessageDigest.getInstance("SHA-256")
        return object : HashStream {
            override fun update(data: ByteArray, offset: Int, length: Int) = md.update(data, offset, length)
            override fun finish(): ByteArray = md.digest()
        }
    }
}

/** AES-256-GCM. Each chunk gets a fresh random 12-byte nonce, stored in front of the ciphertext. */
class AesGcmChunkCrypto(key: ByteArray) : ChunkCrypto {
    private val secret: SecretKeySpec
    private val random = SecureRandom()

    init {
        require(key.size == 32) { "Key must be 32 bytes" }
        secret = SecretKeySpec(key, "AES")
    }

    override fun encrypt(plain: ByteArray, aad: ByteArray): ByteArray {
        val nonce = ByteArray(NONCE).also(random::nextBytes)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, secret, GCMParameterSpec(TAG_BITS, nonce))
        cipher.updateAAD(aad)
        return nonce + cipher.doFinal(plain)
    }

    override fun decrypt(sealed: ByteArray, aad: ByteArray): ByteArray {
        if (sealed.size < NONCE + TAG_BITS / 8) throw CryptoException("Sealed data is too short")
        try {
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, secret, GCMParameterSpec(TAG_BITS, sealed.copyOfRange(0, NONCE)))
            cipher.updateAAD(aad)
            return cipher.doFinal(sealed, NONCE, sealed.size - NONCE)
        } catch (e: GeneralSecurityException) {
            throw CryptoException("Chunk failed authentication", e)
        }
    }

    private companion object {
        const val NONCE = 12
        const val TAG_BITS = 128
    }
}

/**
 * One side of the key agreement done when two devices pair. Each device sends its public key through the
 * backend's pairing record; the private key never leaves the device. Both sides derive the same 256-bit key.
 * X25519 needs Android 13 or newer; older Android versions need a library such as BouncyCastle or libsodium.
 */
class SessionKeyPair private constructor(private val pair: KeyPair) {
    val publicKeyBase64: String = Base64.getEncoder().encodeToString(pair.public.encoded)

    fun deriveSessionKey(peerPublicKeyBase64: String, pairingId: String): ByteArray {
        val peerKey = try {
            KeyFactory.getInstance("X25519").generatePublic(X509EncodedKeySpec(Base64.getDecoder().decode(peerPublicKeyBase64)))
        } catch (e: Exception) {
            throw CryptoException("Peer public key is not valid", e)
        }
        val agreement = KeyAgreement.getInstance("X25519")
        agreement.init(pair.private)
        agreement.doPhase(peerKey, true)
        val shared = agreement.generateSecret()

        // Both sides must build the same context, so the two public keys go in sorted order.
        val keys = listOf(publicKeyBase64, peerPublicKeyBase64).sorted()
        val context = "axiss-migration-v1|$pairingId|${keys[0]}|${keys[1]}".toByteArray()
        return hkdfSha256(shared, context)
    }

    /** Raw 32-byte X25519 private key (RFC 7748 form), for storing in a secure keystore and for test vectors. */
    val rawPrivateKey: ByteArray get() = pair.private.encoded.copyOfRange(pair.private.encoded.size - 32, pair.private.encoded.size)

    companion object {
        /** Rebuilds a key pair from a raw 32-byte private key. */
        fun fromRawPrivateKey(raw: ByteArray): SessionKeyPair {
            require(raw.size == 32) { "Private key must be 32 bytes" }
            val kf = KeyFactory.getInstance("X25519")
            val priv = kf.generatePrivate(java.security.spec.PKCS8EncodedKeySpec(PKCS8_X25519_PREFIX + raw))
            // The public key is derived by agreeing with the base point (u = 9), which gives clamp(priv) * 9 = the public key.
            val base = ByteArray(32).also { it[0] = 9 }
            val xdh = java.security.spec.XECPublicKeySpec(java.security.spec.NamedParameterSpec.X25519, java.math.BigInteger(1, base.reversedArray()))
            val ka = KeyAgreement.getInstance("X25519"); ka.init(priv); ka.doPhase(kf.generatePublic(xdh), true)
            val pubRaw = ka.generateSecret()
            val pub = kf.generatePublic(X509EncodedKeySpec(SPKI_X25519_PREFIX + pubRaw))
            return SessionKeyPair(KeyPair(pub, priv))
        }

        private val PKCS8_X25519_PREFIX = byteArrayOf(0x30, 0x2e, 0x02, 0x01, 0x00, 0x30, 0x05, 0x06, 0x03, 0x2b, 0x65, 0x6e, 0x04, 0x22, 0x04, 0x20)
        /** What goes to the backend is the X.509 SubjectPublicKeyInfo encoding: this 12-byte prefix plus the 32 raw public key bytes. */
        val SPKI_X25519_PREFIX = byteArrayOf(0x30, 0x2a, 0x30, 0x05, 0x06, 0x03, 0x2b, 0x65, 0x6e, 0x03, 0x21, 0x00)

        /**
         * Six digits derived from the session key. Both phones show it; the two people confirm it matches before sending.
         * If someone swapped a public key in transit the codes differ. Guessing a match has a 1 in a million chance.
         */
        fun confirmationCode(sessionKey: ByteArray): String {
            val d = MessageDigest.getInstance("SHA-256").digest("axiss-confirm-v1".toByteArray() + sessionKey)
            val n = ((d[0].toLong() and 0xff) shl 24 or ((d[1].toLong() and 0xff) shl 16) or ((d[2].toLong() and 0xff) shl 8) or (d[3].toLong() and 0xff)) % 1_000_000
            return n.toString().padStart(6, '0')
        }

        fun generate(): SessionKeyPair = SessionKeyPair(KeyPairGenerator.getInstance("X25519").generateKeyPair())

        /** HKDF (RFC 5869) with an all-zero salt, producing one 32-byte block. */
        internal fun hkdfSha256(ikm: ByteArray, info: ByteArray): ByteArray {
            val extract = Mac.getInstance("HmacSHA256")
            extract.init(SecretKeySpec(ByteArray(32), "HmacSHA256"))
            val prk = extract.doFinal(ikm)
            val expand = Mac.getInstance("HmacSHA256")
            expand.init(SecretKeySpec(prk, "HmacSHA256"))
            expand.update(info)
            expand.update(1.toByte())
            return expand.doFinal()
        }
    }
}
