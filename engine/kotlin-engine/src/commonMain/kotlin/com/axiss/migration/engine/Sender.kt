package com.axiss.migration.engine

class SendSummary(
    val filesVerified: Int,
    val filesFailed: Int,
    val chunksSent: Long,
    val bytesSent: Long,
    val rounds: Int,
)

/**
 * Runs on the source device. Asks the backend which chunks are still missing, sends only those,
 * and repeats until nothing is pending. After a dropped connection or an app restart, create a new
 * Sender and call [run] again: the backend's record of acknowledged chunks decides where to continue.
 */
class Sender(
    private val jobId: String,
    private val control: ControlPlane,
    private val peer: Peer,
    private val sources: SourceResolver,
    private val crypto: ChunkCrypto,
    private val hasher: Hasher,
    private val chunkSize: Int,
    private val maxChunkAttempts: Int = 3,
    private val maxRounds: Int = 10,
) {
    private var verified = 0
    private var failed = 0
    private var chunksSent = 0L
    private var bytesSent = 0L

    suspend fun run(): SendSummary {
        var rounds = 0
        while (true) {
            val state = control.resume(jobId)
            if (state.files.isEmpty()) break
            rounds++
            if (rounds > maxRounds) {
                throw TransferException("Gave up after $maxRounds rounds with ${state.remainingFiles} files still pending")
            }
            for (file in state.files) sendFile(file)
        }
        return SendSummary(verified, failed, chunksSent, bytesSent, rounds)
    }

    private suspend fun sendFile(f: ResumeFile) {
        val source = sources.open(f.path)
        if (source == null) {
            reportFailed(f, "file unreadable")
            return
        }
        try {
            if (source.size != f.size) {
                reportFailed(f, "file changed since scan")
                return
            }
            expectAck(peer.handle(Frame.FileStart(f.fileId, crypto.encrypt(FileMeta(f.path, f.size).encode(), metaAad(f.fileId)))), f)
            for (index in f.missing) sendChunk(f, source, index)
            when (val reply = peer.handle(Frame.FileEnd(f.fileId))) {
                is Reply.FileResult -> when (reply.outcome) {
                    FileOutcome.VERIFIED -> verified++
                    FileOutcome.FAILED -> failed++
                    FileOutcome.RETRY -> Unit // the backend cleared its progress; the next round sends the file again
                }
                is Reply.Reject -> throw TransferException("Receiver rejected the end of ${f.path}: ${reply.reason}")
                Reply.Ack -> throw TransferException("Receiver gave an unexpected reply at the end of ${f.path}")
            }
        } catch (e: SourceReadException) {
            reportFailed(f, "read error: ${e.message}")
        } finally {
            source.close()
        }
    }

    private suspend fun reportFailed(f: ResumeFile, reason: String) {
        control.failFile(jobId, f.fileId, reason)
        failed++
    }

    private suspend fun sendChunk(f: ResumeFile, source: FileSource, index: Int) {
        val length = Chunking.chunkLength(f.size, chunkSize, index)
        val plain = source.read(Chunking.offset(index, chunkSize), length)
        val frame = Frame.Chunk(f.fileId, index, hasher.sha256Hex(plain), crypto.encrypt(plain, chunkAad(f.fileId, index)))
        var attempt = 0
        while (true) {
            when (val reply = peer.handle(frame)) {
                Reply.Ack -> {
                    chunksSent++
                    bytesSent += length
                    return
                }
                is Reply.Reject -> {
                    attempt++
                    if (!reply.retryable || attempt >= maxChunkAttempts) {
                        throw TransferException("Chunk $index of ${f.path} rejected: ${reply.reason}")
                    }
                }
                is Reply.FileResult -> throw TransferException("Receiver gave an unexpected reply to chunk $index of ${f.path}")
            }
        }
    }

    private fun expectAck(reply: Reply, f: ResumeFile) {
        if (reply is Reply.Reject) throw TransferException("Receiver refused ${f.path}: ${reply.reason}")
        if (reply !is Reply.Ack) throw TransferException("Receiver gave an unexpected reply for ${f.path}")
    }
}
