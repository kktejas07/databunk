package com.axiss.migration.engine.jvm

import com.axiss.migration.engine.FileHasher
import com.axiss.migration.engine.FileLister
import com.axiss.migration.engine.ListedFile
import com.axiss.migration.engine.toHex
import java.io.File
import java.io.IOException
import java.nio.file.Files
import java.nio.file.FileVisitResult
import java.nio.file.Path
import java.nio.file.SimpleFileVisitor
import java.nio.file.attribute.BasicFileAttributes

class JvmFileLister(private val root: File) : FileLister {
    override fun list(): Sequence<ListedFile> {
        val base = root.canonicalFile.toPath()
        val found = mutableListOf<ListedFile>()
        // Not Files.walk: that stops the whole scan at the first folder it may not open, and Android always has some (Android/data).
        Files.walkFileTree(base, object : SimpleFileVisitor<Path>() {
            override fun visitFile(p: Path, a: BasicFileAttributes): FileVisitResult {
                if (a.isRegularFile) // links are not followed, so a link is not a regular file here
                    found += ListedFile("/" + base.relativize(p).joinToString("/"), a.size(), a.lastModifiedTime().toMillis(), a.lastAccessTime().toMillis())
                return FileVisitResult.CONTINUE
            }
            override fun visitFileFailed(p: Path, e: IOException) = if (p == base) throw e else FileVisitResult.CONTINUE
            override fun postVisitDirectory(p: Path, e: IOException?) = FileVisitResult.CONTINUE
        })
        return found.sortedBy { it.path }.asSequence()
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
