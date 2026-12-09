package com.axiss.migration.engine.jvm

import com.axiss.migration.engine.ConnectionLostException
import com.axiss.migration.engine.Frame
import com.axiss.migration.engine.FrameCodec
import com.axiss.migration.engine.FrameFormatException
import com.axiss.migration.engine.Peer
import com.axiss.migration.engine.Reply
import java.io.BufferedInputStream
import java.io.BufferedOutputStream
import java.io.DataInputStream
import java.io.DataOutputStream
import java.io.IOException
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.net.SocketTimeoutException

/** Largest message accepted from the link: a 64 MB chunk plus sealing overhead and headers. A hostile peer cannot make us allocate more. */
const val MAX_MESSAGE_BYTES = 64 * 1024 * 1024 + 4096

private fun writeMessage(out: DataOutputStream, data: ByteArray) {
    out.writeInt(data.size)
    out.write(data)
    out.flush()
}

private fun readMessage(input: DataInputStream): ByteArray {
    val n = input.readInt()
    if (n < 0 || n > MAX_MESSAGE_BYTES) throw FrameFormatException("message length $n is not allowed")
    val buf = ByteArray(n)
    input.readFully(buf)
    return buf
}

/**
 * The sending device's side of a TCP link (Wi-Fi Direct, LAN, or USB tethering all give an IP link).
 * Messages are a 4-byte length followed by the binary frame. Contents are sealed by the engine, so this layer
 * only moves bytes; anything that is not validly sealed with the pairing key is refused by the receiver.
 */
class TcpPeer(private val socket: Socket) : Peer, AutoCloseable {
    private val out = DataOutputStream(BufferedOutputStream(socket.getOutputStream(), 1 shl 16))
    private val input = DataInputStream(BufferedInputStream(socket.getInputStream(), 1 shl 16))

    override suspend fun handle(frame: Frame): Reply = try {
        writeMessage(out, FrameCodec.encode(frame))
        FrameCodec.decodeReply(readMessage(input))
    } catch (e: IOException) {
        throw ConnectionLostException("link lost: ${e.message}", e)
    } catch (e: FrameFormatException) {
        close()
        throw ConnectionLostException("receiver sent something unreadable", e)
    }

    override fun close() = try { socket.close() } catch (_: IOException) {}

    companion object {
        fun connect(host: String, port: Int, connectTimeoutMs: Int = 10_000, readTimeoutMs: Int = 60_000): TcpPeer {
            val s = Socket()
            try {
                s.connect(InetSocketAddress(host, port), connectTimeoutMs)
            } catch (e: IOException) {
                throw ConnectionLostException("cannot reach $host:$port: ${e.message}", e)
            }
            s.soTimeout = readTimeoutMs
            s.tcpNoDelay = true
            return TcpPeer(s)
        }
    }
}

/**
 * The receiving device's side. Accepts one sender at a time and hands each frame to [peer].
 * Run [serve] on a background thread (on Android, from a foreground service).
 */
class TcpPeerServer(private val peer: Peer, port: Int = 0, bind: String = "0.0.0.0", private val idleTimeoutMs: Int = 60_000) : AutoCloseable {
    private val server = ServerSocket().also { it.reuseAddress = true; it.bind(InetSocketAddress(bind, port)) }
    @Volatile private var closed = false

    val port: Int get() = server.localPort

    /** Serves senders until [close] is called. A dropped or misbehaving sender never stops the server. */
    fun serve(onSession: (String) -> Unit = {}) {
        while (!closed) {
            val socket = try { server.accept() } catch (e: IOException) { if (closed) return else continue }
            try {
                socket.soTimeout = idleTimeoutMs
                socket.tcpNoDelay = true
                onSession("connected")
                serveOne(socket)
            } catch (e: Exception) {
                onSession("ended: ${e.javaClass.simpleName}")
            } finally {
                try { socket.close() } catch (_: IOException) {}
            }
        }
    }

    private fun serveOne(socket: Socket) {
        val input = DataInputStream(BufferedInputStream(socket.getInputStream(), 1 shl 16))
        val out = DataOutputStream(BufferedOutputStream(socket.getOutputStream(), 1 shl 16))
        while (true) {
            val data = try { readMessage(input) } catch (e: java.io.EOFException) { return } catch (e: SocketTimeoutException) { return }
            val reply = runBlockingCompat { peer.handle(FrameCodec.decode(data)) }
            writeMessage(out, FrameCodec.encodeReply(reply))
        }
    }

    override fun close() {
        closed = true
        try { server.close() } catch (_: IOException) {}
    }
}
