package com.axiss.migration.engine

class PairingStarted(val pairingId: String, val code: String)
class PairingInfo(val pairingId: String, val status: String, val sourcePublicKey: String?, val targetPublicKey: String?, val expired: Boolean, val targetDeviceId: String? = null)

/** The backend's pairing endpoints. The backend only relays public keys; private keys never leave a phone. */
interface PairingApi {
    suspend fun create(sourceDeviceId: String, publicKey: String): PairingStarted
    /** Returns the source's public key. Throws [ControlPlaneException] for a wrong, expired or locked-out code. */
    suspend fun claim(code: String, targetDeviceId: String, publicKey: String): PairingInfo
    suspend fun get(pairingId: String): PairingInfo
}
