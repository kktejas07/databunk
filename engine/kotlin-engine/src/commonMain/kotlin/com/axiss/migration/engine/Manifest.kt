package com.axiss.migration.engine

class ManifestEntry(
    val path: String,
    val size: Long,
    val sha256: String,
    val mime: String?,
    val modifiedAtMillis: Long?,
    val accessedAtMillis: Long?,
)

/** Uploads the file list (names, sizes, hashes only; never content) so the backend can analyse and plan. */
interface ManifestApi {
    suspend fun uploadManifest(jobId: String, entries: List<ManifestEntry>, final: Boolean)
}

class ScanSummary(val files: Int, val bytes: Long, val skippedUnreadable: Int, val batches: Int)

/** Finds the files to migrate. Implementations must not follow symlinks and must report paths starting with "/". */
interface FileLister {
    fun list(): Sequence<ListedFile>
}

class ListedFile(val path: String, val size: Long, val modifiedAtMillis: Long?, val accessedAtMillis: Long?)

interface FileHasher {
    /** Null when the file cannot be read. */
    fun sha256(path: String): String?
}

class Scanner(
    private val lister: FileLister,
    private val hasher: FileHasher,
    private val api: ManifestApi,
    private val mimeOf: (String) -> String? = { null },
    private val batchSize: Int = 500,
) {
    /** Hashes every file and uploads in batches, so a phone with 100,000 files never holds them all at once. */
    suspend fun run(jobId: String): ScanSummary {
        require(batchSize in 1..5000)
        val batch = ArrayList<ManifestEntry>()
        var files = 0; var bytes = 0L; var skipped = 0; var batches = 0
        suspend fun flush(final: Boolean) {
            api.uploadManifest(jobId, batch.toList(), final)
            batch.clear(); batches++
        }
        for (f in lister.list()) {
            val h = hasher.sha256(f.path)
            if (h == null) { skipped++; continue }
            batch += ManifestEntry(f.path, f.size, h, mimeOf(f.path), f.modifiedAtMillis, f.accessedAtMillis)
            files++; bytes += f.size
            if (batch.size >= batchSize) flush(false)
        }
        flush(true) // always send a final batch, even an empty one, so the backend knows the scan is complete
        return ScanSummary(files, bytes, skipped, batches)
    }
}
