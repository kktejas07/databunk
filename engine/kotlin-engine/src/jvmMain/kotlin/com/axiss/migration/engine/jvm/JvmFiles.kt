package com.axiss.migration.engine.jvm

import com.axiss.migration.engine.FileSink
import com.axiss.migration.engine.FileSource
import com.axiss.migration.engine.Hasher
import com.axiss.migration.engine.SinkException
import com.axiss.migration.engine.SinkFactory
import com.axiss.migration.engine.SourceReadException
import com.axiss.migration.engine.SourceResolver
import com.axiss.migration.engine.UnsafePathException
import com.axiss.migration.engine.toHex
import java.io.File
import java.io.IOException
import java.io.RandomAccessFile

object SafePaths {
    /** Maps a manifest path such as /DCIM/a.jpg to a file under [root]. Refuses anything that would escape it. */
    fun resolve(root: File, path: String): File {
        if (path.indexOf('\u0000') >= 0) throw UnsafePathException("path contains a NUL character")
        val parts = path.replace('\\', '/').split('/').filter { it.isNotEmpty() && it != "." }
        if (parts.isEmpty()) throw UnsafePathException("path is empty")
        if (parts.any { it == ".." }) throw UnsafePathException("path climbs out of the folder")
        val base = root.canonicalFile
        val target = File(base, parts.joinToString(File.separator)).canonicalFile
        if (!target.path.startsWith(base.path + File.separator)) throw UnsafePathException("path resolves outside the folder")
        return target
    }
}

class JvmFileSource(file: File) : FileSource {
    private val raf = RandomAccessFile(file, "r")
    override val size: Long = raf.length()

    // Blocking I/O: on Android call the engine from Dispatchers.IO.
    override suspend fun read(offset: Long, length: Int): ByteArray = try {
        val buf = ByteArray(length)
        raf.seek(offset)
        raf.readFully(buf)
        buf
    } catch (e: IOException) {
        throw SourceReadException("cannot read at offset $offset", e)
    }

    override fun close() = raf.close()
}

class JvmSourceResolver(private val root: File) : SourceResolver {
    override suspend fun open(path: String): FileSource? = try {
        val file = SafePaths.resolve(root, path)
        if (file.isFile) JvmFileSource(file) else null
    } catch (e: UnsafePathException) {
        null
    } catch (e: IOException) {
        null
    }
}

class JvmFileSink(private val raf: RandomAccessFile) : FileSink {
    override suspend fun write(offset: Long, data: ByteArray) {
        try {
            raf.seek(offset)
            raf.write(data)
            raf.channel.force(false) // the chunk is acknowledged to the backend next, so it must be on disk
        } catch (e: IOException) {
            throw SinkException("write failed at offset $offset", e)
        }
    }

    override suspend fun sha256(hasher: Hasher): String {
        try {
            val stream = hasher.stream()
            val buf = ByteArray(1 shl 20)
            raf.seek(0)
            var left = raf.length()
            while (left > 0) {
                val n = raf.read(buf, 0, minOf(buf.size.toLong(), left).toInt())
                if (n < 0) break
                stream.update(buf, 0, n)
                left -= n
            }
            return stream.finish().toHex()
        } catch (e: IOException) {
            throw SinkException("cannot read back the received file", e)
        }
    }

    override fun close() = raf.close()
}

class JvmSinkFactory(private val root: File) : SinkFactory {
    override suspend fun open(fileId: String, path: String, size: Long): FileSink {
        val file = SafePaths.resolve(root, path)
        try {
            file.parentFile?.mkdirs()
            val raf = RandomAccessFile(file, "rw")
            // Keep any chunks already written; only fix the length.
            if (raf.length() != size) raf.setLength(size)
            return JvmFileSink(raf)
        } catch (e: IOException) {
            throw SinkException("cannot create the destination file", e)
        }
    }
}
