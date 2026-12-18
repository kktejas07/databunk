package com.axiss.migration.engine

class ByteWriter {
    private var buf = ByteArray(64)
    private var size = 0

    private fun ensure(extra: Int) {
        if (size + extra > buf.size) buf = buf.copyOf(maxOf(buf.size * 2, size + extra))
    }

    fun u8(v: Int) {
        ensure(1)
        buf[size++] = v.toByte()
    }

    fun i32(v: Int) {
        ensure(4)
        for (shift in intArrayOf(24, 16, 8, 0)) buf[size++] = (v ushr shift).toByte()
    }

    fun i64(v: Long) {
        ensure(8)
        for (i in 7 downTo 0) buf[size++] = (v ushr (i * 8)).toByte()
    }

    fun bytes(b: ByteArray) {
        i32(b.size)
        ensure(b.size)
        b.copyInto(buf, size)
        size += b.size
    }

    fun str(s: String) = bytes(s.encodeToByteArray())

    fun toByteArray(): ByteArray = buf.copyOf(size)
}

/** Reads fields written by [ByteWriter]. Every length is checked, so a hostile peer cannot force a huge allocation. */
class ByteReader(private val data: ByteArray) {
    private var pos = 0

    private fun need(n: Int) {
        if (n < 0 || n > data.size - pos) throw FrameFormatException("Truncated or oversized field")
    }

    fun u8(): Int {
        need(1)
        return data[pos++].toInt() and 0xff
    }

    fun i32(): Int {
        need(4)
        var v = 0
        repeat(4) { v = (v shl 8) or (data[pos++].toInt() and 0xff) }
        return v
    }

    fun i64(): Long {
        need(8)
        var v = 0L
        repeat(8) { v = (v shl 8) or (data[pos++].toLong() and 0xff) }
        return v
    }

    fun bytes(): ByteArray {
        val n = i32()
        need(n)
        val out = data.copyOfRange(pos, pos + n)
        pos += n
        return out
    }

    fun str(): String = bytes().decodeToString()

    fun finish() {
        if (pos != data.size) throw FrameFormatException("Unexpected trailing bytes")
    }
}

/** What the sender transmits to the receiver. */
sealed class Frame {
    /** Announces a file. The path and size travel sealed, so file names are not visible on the link. */
    class FileStart(val fileId: String, val sealedMeta: ByteArray) : Frame()

    class Chunk(val fileId: String, val index: Int, val plainSha256: String, val sealedData: ByteArray) : Frame() {
        fun withSealedData(data: ByteArray) = Chunk(fileId, index, plainSha256, data)
    }

    class FileEnd(val fileId: String) : Frame()
}

sealed class Reply {
    data object Ack : Reply()
    class Reject(val reason: String, val retryable: Boolean) : Reply()
    class FileResult(val outcome: FileOutcome) : Reply()
}

/** The receiving side as the sender sees it. A real transport sends encoded frames over USB or Wi-Fi Direct. */
interface Peer {
    /** Throws [ConnectionLostException] if the link drops. */
    suspend fun handle(frame: Frame): Reply
}

object FrameCodec {
    private const val START = 1
    private const val CHUNK = 2
    private const val END = 3
    private const val ACK = 1
    private const val REJECT = 2
    private const val RESULT = 3

    fun encode(frame: Frame): ByteArray {
        val w = ByteWriter()
        when (frame) {
            is Frame.FileStart -> { w.u8(START); w.str(frame.fileId); w.bytes(frame.sealedMeta) }
            is Frame.Chunk -> { w.u8(CHUNK); w.str(frame.fileId); w.i32(frame.index); w.str(frame.plainSha256); w.bytes(frame.sealedData) }
            is Frame.FileEnd -> { w.u8(END); w.str(frame.fileId) }
        }
        return w.toByteArray()
    }

    fun decode(data: ByteArray): Frame {
        val r = ByteReader(data)
        val frame = when (r.u8()) {
            START -> Frame.FileStart(r.str(), r.bytes())
            CHUNK -> Frame.Chunk(r.str(), r.i32(), r.str(), r.bytes())
            END -> Frame.FileEnd(r.str())
            else -> throw FrameFormatException("Unknown frame type")
        }
        r.finish()
        return frame
    }

    fun encodeReply(reply: Reply): ByteArray {
        val w = ByteWriter()
        when (reply) {
            Reply.Ack -> w.u8(ACK)
            is Reply.Reject -> { w.u8(REJECT); w.str(reply.reason); w.u8(if (reply.retryable) 1 else 0) }
            is Reply.FileResult -> { w.u8(RESULT); w.u8(reply.outcome.ordinal) }
        }
        return w.toByteArray()
    }

    fun decodeReply(data: ByteArray): Reply {
        val r = ByteReader(data)
        val reply = when (r.u8()) {
            ACK -> Reply.Ack
            REJECT -> Reply.Reject(r.str(), r.u8() == 1)
            RESULT -> {
                val i = r.u8()
                Reply.FileResult(FileOutcome.entries.getOrNull(i) ?: throw FrameFormatException("Unknown outcome"))
            }
            else -> throw FrameFormatException("Unknown reply type")
        }
        r.finish()
        return reply
    }
}

/** File name and size, sealed inside [Frame.FileStart]. */
class FileMeta(val path: String, val size: Long) {
    fun encode(): ByteArray {
        val w = ByteWriter()
        w.i64(size)
        w.str(path)
        return w.toByteArray()
    }

    companion object {
        fun decode(data: ByteArray): FileMeta {
            val r = ByteReader(data)
            val size = r.i64()
            val path = r.str()
            r.finish()
            if (size < 0) throw FrameFormatException("Negative file size")
            return FileMeta(path, size)
        }
    }
}
