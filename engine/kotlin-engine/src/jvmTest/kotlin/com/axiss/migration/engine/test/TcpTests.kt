package com.axiss.migration.engine.test

import com.axiss.migration.engine.ConnectionLostException
import com.axiss.migration.engine.Frame
import com.axiss.migration.engine.Peer
import com.axiss.migration.engine.Reply
import com.axiss.migration.engine.jvm.TcpPeer
import com.axiss.migration.engine.jvm.TcpPeerServer
import java.io.DataOutputStream
import java.net.Socket
import kotlin.concurrent.thread

private fun <T> withServer(rig: Rig, body: (TcpPeerServer, com.axiss.migration.engine.Receiver) -> T): T {
    val receiver = rig.receiver()
    val server = TcpPeerServer(receiver, bind = "127.0.0.1", idleTimeoutMs = 5_000)
    val t = thread(isDaemon = true) { server.serve() }
    try { return body(server, receiver) } finally { server.close(); t.join(2000) }
}

fun registerTcp() {
    test("tcp: a full transfer over a real socket arrives byte for byte") {
        val files = mapOf("/a.bin" to randomBytes(9 * 64 * KB + 17, 80), "/dir/b.bin" to randomBytes(70_000, 81))
        withRig(64 * KB, files) { rig ->
            withServer(rig) { server, _ ->
                TcpPeer.connect("127.0.0.1", server.port).use { peer ->
                    val s = runSuspend { rig.sender(peer).run() }
                    checkEquals(2, s.filesVerified, "verified")
                }
            }
            for ((p, b) in files) check(rig.received(p)?.contentEquals(b) == true, "$p differs")
        }
    }

    test("tcp: socket closed mid-transfer, then a new connection resumes with only the missing chunks") {
        val files = mapOf("/big.bin" to randomBytes(20 * 64 * KB, 82))
        withRig(64 * KB, files) { rig ->
            withServer(rig) { server, receiver ->
                // Wrap the real socket peer so we can cut the cable after 6 chunks.
                val real = TcpPeer.connect("127.0.0.1", server.port)
                var sent = 0
                val cut = object : Peer {
                    override suspend fun handle(frame: Frame): Reply {
                        if (frame is Frame.Chunk && ++sent == 7) { real.close() }
                        return real.handle(frame)
                    }
                }
                val e = expectThrows("cut") { runSuspend { rig.sender(cut).run() } }
                check(e is ConnectionLostException, "expected ConnectionLostException, was $e")
                val acked = rig.control.entries.getValue("f0").acked.size
                check(acked in 5..6, "6 chunks should be acknowledged, was $acked")
                receiver.close()
                TcpPeer.connect("127.0.0.1", server.port).use { peer ->
                    val s = runSuspend { rig.sender(peer).run() }
                    checkEquals((20 - acked).toLong(), s.chunksSent, "only the missing chunks are sent")
                }
            }
            check(rig.received("/big.bin")!!.contentEquals(files.getValue("/big.bin")), "content")
        }
    }

    test("tcp: server survives garbage, an oversized length claim and a connection that just closes") {
        withRig(64 * KB, mapOf("/a.bin" to randomBytes(100_000, 83))) { rig ->
            withServer(rig) { server, _ ->
                Socket("127.0.0.1", server.port).use { DataOutputStream(it.getOutputStream()).apply { writeInt(Int.MAX_VALUE); flush() } }
                Socket("127.0.0.1", server.port).use { DataOutputStream(it.getOutputStream()).apply { writeInt(5); write(byteArrayOf(99, 1, 2, 3, 4)); flush() } }
                Socket("127.0.0.1", server.port).close()
                Thread.sleep(200)
                TcpPeer.connect("127.0.0.1", server.port).use { peer ->
                    checkEquals(1, runSuspend { rig.sender(peer).run() }.filesVerified, "legit sender still works")
                }
            }
        }
    }

    test("tcp: nothing listening gives a clear connection error") {
        val e = expectThrows("refused") { TcpPeer.connect("127.0.0.1", 1, connectTimeoutMs = 500) }
        check(e is ConnectionLostException, "expected ConnectionLostException, was $e")
    }
}
