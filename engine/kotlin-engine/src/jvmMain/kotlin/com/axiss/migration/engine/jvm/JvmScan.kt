package com.axiss.migration.engine.jvm

import com.axiss.migration.engine.FileHasher
import com.axiss.migration.engine.FileLister
import com.axiss.migration.engine.ListedFile
import com.axiss.migration.engine.toHex
import java.io.File
import java.io.IOException
import java.nio.file.Files
import java.nio.file.LinkOption
import java.nio.file.attribute.BasicFileAttributes

class JvmFileLister(private val root: File) : FileLister {
    override fun list(): Sequence<ListedFile> {
        val base = root.canonicalFile.toPath()
        return Files.walk(base).iterator().asSequence().mapNotNull { p ->
            try {
                val a = Files.readAttributes(p, BasicFileAttributes::class.java, LinkOption.NOFOLLOW_LINKS)
                if (!a.isRegularFile) null // skips folders and symlinks
                else ListedFile("/" + base.relativize(p).joinToString("/"), a.size(), a.lastModifiedTime().toMillis(), a.lastAccessTime().toMillis())
            } catch (e: IOException) { null }
        }.sortedBy { it.path }
    }
}

class JvmFileHasher(private val root: File) : FileHasher {
    override fun sha256(path: String): String? = try {
        val file = SafePaths.resolve(root, path)
        val md = java.security.MessageDigest.getInstance("SHA-256")
        file.inputStream().use { s -> val buf = ByteArray(1 shl 20); while (true) { val n = s.read(buf); if (n < 0) break; md.update(buf, 0, n) } }
        md.digest().toHex()
    } catch (e: Exception) { null }
}

fun guessMime(path: String): String? = when (path.substringAfterLast('.', "").lowercase()) {
    "jpg", "jpeg" -> "image/jpeg"; "png" -> "image/png"; "mp4" -> "video/mp4"; "pdf" -> "application/pdf"
    "txt" -> "text/plain"; "doc", "docx" -> "application/msword"; "" -> null; else -> "application/octet-stream"
}
