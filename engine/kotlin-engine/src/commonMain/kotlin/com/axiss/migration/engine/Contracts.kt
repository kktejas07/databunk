package com.axiss.migration.engine

// ---- hashing and encryption (implemented per platform) ----

interface HashStream {
    fun update(data: ByteArray, offset: Int, length: Int)
    fun finish(): ByteArray
}

interface Hasher {
    fun stream(): HashStream
}

fun Hasher.sha256Hex(data: ByteArray): String {
    val s = stream()
    s.update(data, 0, data.size)
    return s.finish().toHex()
}

class CryptoException(message: String, cause: Throwable? = null) : Exception(message, cause)

/** Seals and opens one chunk. `aad` binds the chunk to its file and position so chunks cannot be swapped. */
interface ChunkCrypto {
    fun encrypt(plain: ByteArray, aad: ByteArray): ByteArray

    /** Throws [CryptoException] when the data was altered, the key is wrong or the aad does not match. */
    fun decrypt(sealed: ByteArray, aad: ByteArray): ByteArray
}

fun chunkAad(fileId: String, index: Int): ByteArray {
    val w = ByteWriter()
    w.str("chunk")
    w.str(fileId)
    w.i32(index)
    return w.toByteArray()
}

fun metaAad(fileId: String): ByteArray {
    val w = ByteWriter()
    w.str("meta")
    w.str(fileId)
    return w.toByteArray()
}

// ---- the backend (control plane) ----

data class ResumeFile(
    val fileId: String,
    val path: String,
    val size: Long,
    val sha256: String,
    val chunkCount: Int,
    val missing: List<Int>,
)

data class ResumeState(val status: String, val remainingFiles: Int, val files: List<ResumeFile>)

enum class FileOutcome { VERIFIED, RETRY, FAILED }

class ControlPlaneException(message: String, cause: Throwable? = null) : Exception(message, cause)

/** What the engine needs from the backend. Throws [ControlPlaneException] when it cannot be reached or refuses. */
interface ControlPlane {
    suspend fun resume(jobId: String): ResumeState
    suspend fun ackChunk(jobId: String, fileId: String, index: Int)
    suspend fun completeFile(jobId: String, fileId: String, targetSha256: String): FileOutcome
    suspend fun failFile(jobId: String, fileId: String, reason: String)
}

// ---- local storage ----

interface FileSource {
    val size: Long
    suspend fun read(offset: Long, length: Int): ByteArray
    fun close()
}

interface SourceResolver {
    /** Null when the file no longer exists or cannot be opened. */
    suspend fun open(path: String): FileSource?
}

interface FileSink {
    /** Must be durable before it returns: the chunk is acknowledged to the backend straight afterwards. */
    suspend fun write(offset: Long, data: ByteArray)
    suspend fun sha256(hasher: Hasher): String
    fun close()
}

interface SinkFactory {
    /** Opens or creates the destination file. An existing partial file is kept so a transfer can resume. */
    suspend fun open(fileId: String, path: String, size: Long): FileSink
}
