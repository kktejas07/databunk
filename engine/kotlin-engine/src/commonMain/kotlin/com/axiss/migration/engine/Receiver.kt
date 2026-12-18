package com.axiss.migration.engine

/**
 * Runs on the target device. For each chunk: open it, check its hash, write it to disk, and only then
 * tell the backend it arrived. At the end of a file it hashes what is on disk and asks the backend to
 * compare that with the source's hash.
 */
class Receiver(
    private val jobId: String,
    private val control: ControlPlane,
    private val crypto: ChunkCrypto,
    private val hasher: Hasher,
    private val sinks: SinkFactory,
    private val chunkSize: Int,
) : Peer {
    private class OpenFile(val sink: FileSink, val size: Long)

    private val open = HashMap<String, OpenFile>()

    override suspend fun handle(frame: Frame): Reply = try {
        when (frame) {
            is Frame.FileStart -> start(frame)
            is Frame.Chunk -> chunk(frame)
            is Frame.FileEnd -> end(frame)
        }
    } catch (e: ControlPlaneException) {
        // The chunk is on disk but the backend did not hear about it. The sender will send it again.
        Reply.Reject("backend unreachable: ${e.message}", retryable = true)
    } catch (e: SinkException) {
        Reply.Reject("cannot write: ${e.message}", retryable = false)
    } catch (e: UnsafePathException) {
        Reply.Reject("unsafe path refused", retryable = false)
    }

    /** Release file handles, for example when the link drops. A partial file stays on disk for the next run. */
    fun close() {
        open.values.forEach { it.sink.close() }
        open.clear()
    }

    private suspend fun start(f: Frame.FileStart): Reply {
        val meta = try {
            FileMeta.decode(crypto.decrypt(f.sealedMeta, metaAad(f.fileId)))
        } catch (e: CryptoException) {
            return Reply.Reject("file details could not be opened", retryable = false)
        } catch (e: FrameFormatException) {
            return Reply.Reject("file details are malformed", retryable = false)
        }
        open.remove(f.fileId)?.sink?.close()
        open[f.fileId] = OpenFile(sinks.open(f.fileId, meta.path, meta.size), meta.size)
        return Reply.Ack
    }

    private suspend fun chunk(c: Frame.Chunk): Reply {
        val file = open[c.fileId] ?: return Reply.Reject("file was not announced", retryable = false)
        if (c.index < 0 || c.index >= Chunking.chunkCount(file.size, chunkSize)) {
            return Reply.Reject("chunk index out of range", retryable = false)
        }
        val plain = try {
            crypto.decrypt(c.sealedData, chunkAad(c.fileId, c.index))
        } catch (e: CryptoException) {
            return Reply.Reject("chunk could not be opened", retryable = true)
        }
        if (plain.size != Chunking.chunkLength(file.size, chunkSize, c.index)) {
            return Reply.Reject("wrong chunk length", retryable = true)
        }
        if (hasher.sha256Hex(plain) != c.plainSha256) {
            return Reply.Reject("chunk hash mismatch", retryable = true)
        }
        file.sink.write(Chunking.offset(c.index, chunkSize), plain)
        control.ackChunk(jobId, c.fileId, c.index)
        return Reply.Ack
    }

    private suspend fun end(e: Frame.FileEnd): Reply {
        val file = open[e.fileId] ?: return Reply.Reject("file was not announced", retryable = false)
        val hash = file.sink.sha256(hasher)
        val outcome = control.completeFile(jobId, e.fileId, hash)
        open.remove(e.fileId)
        file.sink.close()
        return Reply.FileResult(outcome)
    }
}
