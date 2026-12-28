package com.axiss.migration.engine.test

import com.axiss.migration.engine.*
import com.axiss.migration.engine.jvm.*
import java.io.File
import java.nio.file.Files

class RecordingApi : ManifestApi {
    val batches = mutableListOf<Pair<List<ManifestEntry>, Boolean>>()
    override suspend fun uploadManifest(jobId: String, entries: List<ManifestEntry>, final: Boolean) { batches += entries to final }
}

fun registerScan() {
    test("scan: hashes every file, batches uploads, marks only the last batch final, skips symlinks and unreadable files") {
        val root = Files.createTempDirectory("scan").toFile()
        val outside = Files.createTempDirectory("scan-out").toFile()
        try {
            File(outside, "secret.txt").writeText("do not scan")
            val data = (0 until 7).associate { "/d$it/f$it.jpg" to randomBytes(100 + it, it.toLong()) }
            data.forEach { (p, b) -> File(root, p.trimStart('/')).apply { parentFile.mkdirs() }.writeBytes(b) }
            Files.createSymbolicLink(File(root, "link").toPath(), outside.toPath())
            Files.createSymbolicLink(File(root, "d0/filelink").toPath(), File(outside, "secret.txt").toPath())
            val unreadable = File(root, "locked.bin").apply { writeBytes(byteArrayOf(1)); setReadable(false, false) }
            val canReadLocked = unreadable.canRead() // running as root, the file stays readable; the test adapts

            val api = RecordingApi()
            val s = runSuspend { Scanner(JvmFileLister(root), JvmFileHasher(root), api, ::guessMime, batchSize = 3).run("job") }
            val expected = 7 + if (canReadLocked) 1 else 0
            checkEquals(expected, s.files, "files scanned")
            checkEquals(if (canReadLocked) 0 else 1, s.skippedUnreadable, "unreadable skipped")
            check(api.batches.last().second && api.batches.dropLast(1).none { it.second }, "only the last batch is final")
            check(api.batches.all { it.first.size <= 3 }, "batch size respected")
            val all = api.batches.flatMap { it.first }.associateBy { it.path }
            check(all.keys.none { "secret" in it || it == "/link" }, "symlinks are never followed")
            for ((p, b) in data) {
                checkEquals(JvmSha256.sha256Hex(b), all.getValue(p).sha256, "hash of $p")
                checkEquals(b.size.toLong(), all.getValue(p).size, "size of $p")
            }
            checkEquals("image/jpeg", all.getValue("/d1/f1.jpg").mime, "mime")
        } finally { root.deleteRecursively(); outside.deleteRecursively() }
    }

    test("scan: a folder that may not be opened (Android always has some) does not stop the scan") {
        val root = Files.createTempDirectory("scan-locked").toFile()
        val locked = File(root, "Android/data").apply { mkdirs() }
        try {
            File(root, "a.txt").writeText("a"); File(root, "z.txt").writeText("z")
            locked.setReadable(false, false); locked.setExecutable(false, false)
            checkEquals(listOf("/a.txt", "/z.txt"), JvmFileLister(root).list().map { it.path }.toList(), "files found") // as root nothing is locked
        } finally { locked.setReadable(true); locked.setExecutable(true); root.deleteRecursively() }
    }

    test("scan: an empty folder still sends one final empty batch") {
        val root = Files.createTempDirectory("scan-empty").toFile()
        try {
            val api = RecordingApi()
            val s = runSuspend { Scanner(JvmFileLister(root), JvmFileHasher(root), api).run("job") }
            checkEquals(0, s.files, "files"); checkEquals(1, api.batches.size, "batches"); check(api.batches[0].second, "final")
        } finally { root.deleteRecursively() }
    }
}
