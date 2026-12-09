package com.axiss.migration.engine.test

import com.axiss.migration.engine.ConnectionLostException
import com.axiss.migration.engine.ControlPlane
import com.axiss.migration.engine.ControlPlaneException
import com.axiss.migration.engine.FileOutcome
import com.axiss.migration.engine.Frame
import com.axiss.migration.engine.FrameCodec
import com.axiss.migration.engine.Peer
import com.axiss.migration.engine.Receiver
import com.axiss.migration.engine.Reply
import com.axiss.migration.engine.ResumeFile
import com.axiss.migration.engine.ResumeState
import com.axiss.migration.engine.Sender
import com.axiss.migration.engine.jvm.AesGcmChunkCrypto
import com.axiss.migration.engine.jvm.JvmSha256
import com.axiss.migration.engine.jvm.JvmSinkFactory
import com.axiss.migration.engine.jvm.JvmSourceResolver
import com.axiss.migration.engine.sha256Hex
import java.io.File
import java.nio.file.Files
import java.security.SecureRandom
import kotlin.coroutines.Continuation
import kotlin.coroutines.EmptyCoroutineContext
import kotlin.coroutines.startCoroutine

/** Runs a suspend block to completion. The engine never really suspends in tests, so this is enough. */
fun <T> runSuspend(block: suspend () -> T): T {
    var result: Result<T>? = null
    block.startCoroutine(Continuation(EmptyCoroutineContext) { result = it })
    return (result ?: error("block suspended")).getOrThrow()
}

fun check(condition: Boolean, message: String) {
    if (!condition) throw AssertionError(message)
}

fun <T> checkEquals(expected: T, actual: T, what: String) {
    if (expected != actual) throw AssertionError("$what: expected <$expected> but was <$actual>")
}

/** Runs [block] and returns the exception it throws, failing the test if it does not throw. */
fun expectThrows(what: String, block: () -> Unit): Throwable {
    try {
        block()
    } catch (e: Throwable) {
        return e
    }
    throw AssertionError("$what: expected an exception")
}

fun randomBytes(size: Int, seed: Long): ByteArray = kotlin.random.Random(seed).nextBytes(size)

/** A stand-in for the backend with the same rules: resume state, chunk acks, and 3 attempts per file. */
class FakeControlPlane : ControlPlane {
    class Entry(val fileId: String, val path: String, val size: Long, val sha256: String, val chunkCount: Int) {
        val acked = sortedSetOf<Int>()
        var attempts = 0
        var state = "pending"
        var failReason: String? = null
    }

    val entries = LinkedHashMap<String, Entry>()
    var ackFailures = 0

    override suspend fun resume(jobId: String): ResumeState {
        val pending = entries.values.filter { it.state == "pending" }
        return ResumeState("transferring", pending.size, pending.map {
            ResumeFile(it.fileId, it.path, it.size, it.sha256, it.chunkCount, (0 until it.chunkCount).filter { i -> i !in it.acked })
        })
    }

    override suspend fun ackChunk(jobId: String, fileId: String, index: Int) {
        if (ackFailures > 0) {
            ackFailures--
            throw ControlPlaneException("backend unreachable")
        }
        entries.getValue(fileId).acked.add(index)
    }

    override suspend fun completeFile(jobId: String, fileId: String, targetSha256: String): FileOutcome {
        val e = entries.getValue(fileId)
        if (e.acked.size < e.chunkCount) throw ControlPlaneException("chunks missing")
        if (targetSha256 == e.sha256) {
            e.state = "verified"
            return FileOutcome.VERIFIED
        }
        e.attempts++
        return if (e.attempts >= 3) {
            e.state = "failed"
            e.failReason = "hash mismatch after 3 attempts"
            FileOutcome.FAILED
        } else {
            e.acked.clear()
            FileOutcome.RETRY
        }
    }

    override suspend fun failFile(jobId: String, fileId: String, reason: String) {
        val e = entries.getValue(fileId)
        e.state = "failed"
        e.failReason = reason
    }
}

/** Sends every frame and reply through the binary wire format, as a real USB or Wi-Fi link would. */
class WirePeer(private val inner: Peer) : Peer {
    override suspend fun handle(frame: Frame): Reply =
        FrameCodec.decodeReply(FrameCodec.encodeReply(inner.handle(FrameCodec.decode(FrameCodec.encode(frame)))))
}

/** Breaks the link or damages chunks on the way, to test recovery. Chunk numbers count from 1. */
class FlakyPeer(private val inner: Peer) : Peer {
    var dropAtChunk = -1
    val corruptChunks = mutableSetOf<Int>()
    var corruptAlways = false
    var seen = 0

    override suspend fun handle(frame: Frame): Reply {
        if (frame is Frame.Chunk) {
            seen++
            if (seen == dropAtChunk) throw ConnectionLostException("cable unplugged")
            if (corruptAlways || seen in corruptChunks) {
                val bad = frame.sealedData.copyOf()
                bad[bad.size / 2] = (bad[bad.size / 2].toInt() xor 0x55).toByte()
                return inner.handle(frame.withSealedData(bad))
            }
        }
        return inner.handle(frame)
    }
}

/** Two temp folders (source and destination), a shared key, and a fake backend that knows the source files. */
class Rig(val chunkSize: Int, files: Map<String, ByteArray>) {
    val src: File = Files.createTempDirectory("engine-src").toFile()
    val dst: File = Files.createTempDirectory("engine-dst").toFile()
    val crypto = AesGcmChunkCrypto(ByteArray(32).also { SecureRandom().nextBytes(it) })
    val control = FakeControlPlane()
    val originals = files

    init {
        files.entries.forEachIndexed { i, (path, bytes) ->
            val f = File(src, path.trimStart('/'))
            f.parentFile.mkdirs()
            f.writeBytes(bytes)
            val chunks = if (bytes.isEmpty()) 0 else (bytes.size + chunkSize - 1) / chunkSize
            control.entries["f$i"] = FakeControlPlane.Entry("f$i", path, bytes.size.toLong(), JvmSha256.sha256Hex(bytes), chunks)
        }
    }

    fun receiver() = Receiver("job", control, crypto, JvmSha256, JvmSinkFactory(dst), chunkSize)

    fun sender(peer: Peer) = Sender("job", control, peer, JvmSourceResolver(src), crypto, JvmSha256, chunkSize)

    fun received(path: String): ByteArray? = File(dst, path.trimStart('/')).takeIf { it.isFile }?.readBytes()

    fun cleanup() {
        src.deleteRecursively()
        dst.deleteRecursively()
    }
}
