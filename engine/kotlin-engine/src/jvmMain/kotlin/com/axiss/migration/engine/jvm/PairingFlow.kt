package com.axiss.migration.engine.jvm

import com.axiss.migration.engine.ControlPlaneException
import com.axiss.migration.engine.PairingApi
import com.axiss.migration.engine.PairingStarted
import com.axiss.migration.engine.TransferException

class PairedSession(val pairingId: String, val sessionKey: ByteArray) {
    val confirmationCode: String get() = SessionKeyPair.confirmationCode(sessionKey)
}

/** Old phone: creates the pairing and shows [PairingStarted.code]; then waits for the new phone to claim it. */
class SourcePairing(private val api: PairingApi, private val sourceDeviceId: String) {
    private val keys = SessionKeyPair.generate()
    lateinit var started: PairingStarted; private set

    suspend fun start(): PairingStarted { started = api.create(sourceDeviceId, keys.publicKeyBase64); return started }

    /** Polls until the other phone has claimed the code. [pause] is injected so tests do not sleep. */
    suspend fun awaitSession(maxPolls: Int = 120, pause: suspend () -> Unit = { Thread.sleep(2000) }): PairedSession {
        repeat(maxPolls) {
            val info = api.get(started.pairingId)
            if (info.expired) throw TransferException("pairing code expired")
            val theirs = info.targetPublicKey
            if (info.status != "open" && theirs != null) return PairedSession(started.pairingId, keys.deriveSessionKey(theirs, started.pairingId))
            pause()
        }
        throw TransferException("the other phone did not enter the code in time")
    }
}

/** New phone: enters the code shown on the old phone. */
class TargetPairing(private val api: PairingApi, private val targetDeviceId: String) {
    private val keys = SessionKeyPair.generate()

    suspend fun claim(code: String): PairedSession {
        val info = api.claim(code, targetDeviceId, keys.publicKeyBase64)
        val theirs = info.sourcePublicKey ?: throw ControlPlaneException("the other phone did not provide a key")
        return PairedSession(info.pairingId, keys.deriveSessionKey(theirs, info.pairingId))
    }
}
