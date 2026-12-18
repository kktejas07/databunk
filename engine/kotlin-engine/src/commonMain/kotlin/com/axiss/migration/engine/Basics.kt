package com.axiss.migration.engine

private const val HEX_DIGITS = "0123456789abcdef"

fun ByteArray.toHex(): String {
    val sb = StringBuilder(size * 2)
    for (b in this) {
        val v = b.toInt() and 0xff
        sb.append(HEX_DIGITS[v ushr 4]).append(HEX_DIGITS[v and 0x0f])
    }
    return sb.toString()
}

/** Raised when the link to the other device drops. The caller reconnects and runs the sender again. */
class ConnectionLostException(message: String, cause: Throwable? = null) : Exception(message, cause)

/** Raised when a transfer cannot continue and retrying will not help. */
class TransferException(message: String, cause: Throwable? = null) : Exception(message, cause)

/** Raised when a local file cannot be read. The file is reported as failed; the transfer carries on. */
class SourceReadException(message: String, cause: Throwable? = null) : Exception(message, cause)

/** Raised when a received file cannot be written. */
class SinkException(message: String, cause: Throwable? = null) : Exception(message, cause)

/** Raised when a sender asks for a path outside the destination folder. */
class UnsafePathException(message: String) : Exception(message)

class FrameFormatException(message: String) : Exception(message)

object Chunking {
    fun chunkCount(size: Long, chunkSize: Int): Int =
        if (size == 0L) 0 else ((size + chunkSize - 1) / chunkSize).toInt()

    fun offset(index: Int, chunkSize: Int): Long = index.toLong() * chunkSize

    fun chunkLength(size: Long, chunkSize: Int, index: Int): Int {
        val start = offset(index, chunkSize)
        require(index >= 0 && start < size) { "Chunk $index is outside a file of $size bytes" }
        return minOf(chunkSize.toLong(), size - start).toInt()
    }
}
