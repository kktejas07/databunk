package com.axiss.migration.engine.test

import com.axiss.migration.engine.Chunking
import com.axiss.migration.engine.ConnectionLostException
import com.axiss.migration.engine.CryptoException
import com.axiss.migration.engine.FileMeta
import com.axiss.migration.engine.FileOutcome
import com.axiss.migration.engine.Frame
import com.axiss.migration.engine.FrameCodec
import com.axiss.migration.engine.FrameFormatException
import com.axiss.migration.engine.Reply
import com.axiss.migration.engine.TransferException
import com.axiss.migration.engine.UnsafePathException
import com.axiss.migration.engine.chunkAad
import com.axiss.migration.engine.jvm.AesGcmChunkCrypto
import com.axiss.migration.engine.jvm.SafePaths
import com.axiss.migration.engine.jvm.SessionKeyPair
import com.axiss.migration.engine.metaAad
import com.axiss.migration.engine.sha256Hex
import java.io.File
import java.nio.file.Files

const val KB = 1024

val tests = mutableListOf<Pair<String, () -> Unit>>()

fun test(name: String, body: () -> Unit) {
    tests += name to body
}

/** Builds a rig, runs the body, and always cleans up the temp folders. */
fun withRig(chunkSize: Int, files: Map<String, ByteArray>, body: (Rig) -> Unit) {
    val rig = Rig(chunkSize, files)
    try {
        body(rig)
    } finally {
        rig.cleanup()
    }
}

fun registerAll() {
    // ---------- building blocks ----------

    test("chunk maths") {
        checkEquals(0, Chunking.chunkCount(0, 1024), "empty file")
        checkEquals(1, Chunking.chunkCount(1, 1024), "one byte")
        checkEquals(1, Chunking.chunkCount(1024, 1024), "exactly one chunk")
        checkEquals(2, Chunking.chunkCount(1025, 1024), "one byte over")
        checkEquals(1024, Chunking.chunkLength(2500, 1024, 1), "middle chunk")
        checkEquals(452, Chunking.chunkLength(2500, 1024, 2), "last chunk")
        expectThrows("index past the end") { Chunking.chunkLength(2500, 1024, 3) }
    }

    test("wire format round trips every frame and reply") {
        val start = FrameCodec.decode(FrameCodec.encode(Frame.FileStart("f1", byteArrayOf(1, 2, 3)))) as Frame.FileStart
        checkEquals("f1", start.fileId, "file id")
        check(start.sealedMeta.contentEquals(byteArrayOf(1, 2, 3)), "meta bytes")
        val chunk = FrameCodec.decode(FrameCodec.encode(Frame.Chunk("f1", 7, "ab".repeat(32), randomBytes(100, 1)))) as Frame.Chunk
        checkEquals(7, chunk.index, "chunk index")
        checkEquals("f1", (FrameCodec.decode(FrameCodec.encode(Frame.FileEnd("f1"))) as Frame.FileEnd).fileId, "end")
        check(FrameCodec.decodeReply(FrameCodec.encodeReply(Reply.Ack)) === Reply.Ack, "ack")
        val reject = FrameCodec.decodeReply(FrameCodec.encodeReply(Reply.Reject("nope", true))) as Reply.Reject
        check(reject.reason == "nope" && reject.retryable, "reject")
        for (o in FileOutcome.entries) {
            val r = FrameCodec.decodeReply(FrameCodec.encodeReply(Reply.FileResult(o))) as Reply.FileResult
            checkEquals(o, r.outcome, "outcome")
        }
        val meta = FileMeta.decode(FileMeta("/a/b.jpg", 123456789012L).encode())
        check(meta.path == "/a/b.jpg" && meta.size == 123456789012L, "file meta")
    }

    test("wire format rejects truncated, oversized and unknown input") {
        val good = FrameCodec.encode(Frame.Chunk("f1", 0, "00", randomBytes(50, 2)))
        expectThrows("truncated") { FrameCodec.decode(good.copyOf(good.size - 5)) }
        expectThrows("trailing bytes") { FrameCodec.decode(good + byteArrayOf(0)) }
        expectThrows("unknown type") { FrameCodec.decode(byteArrayOf(99)) }
        // A field that claims to be 2 GB long inside a tiny buffer must fail, not allocate.
        val e = expectThrows("oversized length") { FrameCodec.decode(byteArrayOf(3, 0x7f, -1, -1, -1)) }
        check(e is FrameFormatException, "oversized length should be a FrameFormatException, was $e")
        expectThrows("negative length") { FrameCodec.decode(byteArrayOf(3, -1, -1, -1, -1)) }
        expectThrows("negative size in meta") { FileMeta.decode(FileMeta("/x", -1).encode()) }
    }

    test("AES-GCM round trip, tampering, wrong key and wrong position are all detected") {
        val key = randomBytes(32, 3)
        val crypto = AesGcmChunkCrypto(key)
        val plain = randomBytes(5000, 4)
        val aad = chunkAad("file1", 4)
        val sealed = crypto.encrypt(plain, aad)
        check(sealed.size == plain.size + 12 + 16, "nonce and tag overhead")
        check(crypto.decrypt(sealed, aad).contentEquals(plain), "round trip")
        check(!crypto.encrypt(plain, aad).contentEquals(sealed), "a fresh nonce every time")

        val flipped = sealed.copyOf().also { it[100] = (it[100].toInt() xor 1).toByte() }
        check(expectThrows("tampered") { crypto.decrypt(flipped, aad) } is CryptoException, "tamper")
        check(expectThrows("wrong key") { AesGcmChunkCrypto(randomBytes(32, 5)).decrypt(sealed, aad) } is CryptoException, "key")
        check(expectThrows("moved to another chunk") { crypto.decrypt(sealed, chunkAad("file1", 5)) } is CryptoException, "index")
        check(expectThrows("moved to another file") { crypto.decrypt(sealed, chunkAad("file2", 4)) } is CryptoException, "file")
        check(expectThrows("too short") { crypto.decrypt(ByteArray(10), aad) } is CryptoException, "short")
        expectThrows("bad key size") { AesGcmChunkCrypto(ByteArray(16)) }
    }

    test("both devices derive the same session key, and nobody else can") {
        val a = SessionKeyPair.generate()
        val b = SessionKeyPair.generate()
        val keyA = a.deriveSessionKey(b.publicKeyBase64, "pairing-1")
        val keyB = b.deriveSessionKey(a.publicKeyBase64, "pairing-1")
        check(keyA.size == 32 && keyA.contentEquals(keyB), "same key on both sides")
        check(!keyA.contentEquals(a.deriveSessionKey(b.publicKeyBase64, "pairing-2")), "different pairing, different key")
        val eve = SessionKeyPair.generate()
        check(!keyA.contentEquals(eve.deriveSessionKey(a.publicKeyBase64, "pairing-1")), "a third device gets a different key")
        check(a.publicKeyBase64.length < 200, "fits the backend's public key field")
        check(expectThrows("garbage key") { a.deriveSessionKey("not-a-key", "p") } is CryptoException, "invalid peer key")
        val sealed = AesGcmChunkCrypto(keyA).encrypt(byteArrayOf(1, 2, 3), metaAad("f"))
        check(AesGcmChunkCrypto(keyB).decrypt(sealed, metaAad("f")).contentEquals(byteArrayOf(1, 2, 3)), "interoperable")
    }

    test("paths cannot escape the destination folder") {
        val root = Files.createTempDirectory("paths").toFile()
        try {
            check(SafePaths.resolve(root, "/DCIM/a.jpg").path.endsWith("DCIM${File.separator}a.jpg"), "normal path")
            check(SafePaths.resolve(root, "C:\\Users\\x\\a.jpg").canonicalPath.startsWith(root.canonicalPath), "windows style")
            for (bad in listOf("../evil", "/a/../../evil", "a/..", "", "/", "a\u0000b", "..\\evil")) {
                check(expectThrows("path '$bad'") { SafePaths.resolve(root, bad) } is UnsafePathException, "should refuse '$bad'")
            }
            // A symlink planted inside the folder must not lead outside it.
            val outside = Files.createTempDirectory("outside").toFile()
            Files.createSymbolicLink(File(root, "link").toPath(), outside.toPath())
            check(expectThrows("symlink escape") { SafePaths.resolve(root, "/link/x.txt") } is UnsafePathException, "symlink")
            outside.deleteRecursively()
        } finally {
            root.deleteRecursively()
        }
    }

    // ---------- whole transfers ----------

    test("transfer: every file arrives byte for byte, including empty and exact-multiple sizes") {
        val files = mapOf(
            "/DCIM/a.jpg" to randomBytes(700_000, 10),
            "/DCIM/exact.bin" to randomBytes(64 * KB, 11),
            "/Docs/2026/notes.txt" to randomBytes(200_000, 12),
            "/tiny.dat" to randomBytes(1, 13),
            "/empty.dat" to ByteArray(0),
        )
        withRig(64 * KB, files) { rig ->
            val receiver = rig.receiver()
            val summary = runSuspend { rig.sender(WirePeer(receiver)).run() }
            checkEquals(5, summary.filesVerified, "verified files")
            checkEquals(0, summary.filesFailed, "failed files")
            checkEquals(11L + 1 + 4 + 1 + 0, summary.chunksSent, "chunks sent")
            checkEquals(files.values.sumOf { it.size.toLong() }, summary.bytesSent, "bytes sent")
            for ((path, bytes) in files) check(rig.received(path)?.contentEquals(bytes) == true, "$path differs")
            check(rig.control.entries.values.all { it.state == "verified" }, "backend marks all verified")
        }
    }

    test("resume: after the cable drops, only the missing chunks are sent again") {
        val files = mapOf("/big.bin" to randomBytes(20 * 64 * KB, 20), "/small.bin" to randomBytes(100_000, 21))
        withRig(64 * KB, files) { rig ->
            val first = rig.receiver()
            val flaky = FlakyPeer(WirePeer(first)).also { it.dropAtChunk = 8 }
            val e = expectThrows("cable drop") { runSuspend { rig.sender(flaky).run() } }
            check(e is ConnectionLostException, "expected ConnectionLostException, was $e")
            checkEquals(7, rig.control.entries.getValue("f0").acked.size, "chunks acknowledged before the drop")
            first.close()

            // The app restarts: a brand new receiver and sender, same folders, same backend.
            val summary = runSuspend { rig.sender(WirePeer(rig.receiver())).run() }
            checkEquals(13L + 2, summary.chunksSent, "only the 13 missing chunks plus the 2 of the small file")
            checkEquals(2, summary.filesVerified, "verified")
            for ((path, bytes) in files) check(rig.received(path)?.contentEquals(bytes) == true, "$path differs after resume")
        }
    }

    test("backend outage during acks: the chunk is sent again, nothing is lost") {
        withRig(64 * KB, mapOf("/a.bin" to randomBytes(5 * 64 * KB, 30))) { rig ->
            rig.control.ackFailures = 2
            val summary = runSuspend { rig.sender(WirePeer(rig.receiver())).run() }
            checkEquals(1, summary.filesVerified, "verified")
            check(rig.received("/a.bin")!!.contentEquals(rig.originals.getValue("/a.bin")), "content")
        }
    }

    test("backend outage longer than the retry limit stops the transfer with a clear error") {
        withRig(64 * KB, mapOf("/a.bin" to randomBytes(3 * 64 * KB, 31))) { rig ->
            rig.control.ackFailures = 10
            val e = expectThrows("backend down") { runSuspend { rig.sender(WirePeer(rig.receiver())).run() } }
            check(e is TransferException && "rejected" in e.message!!, "expected TransferException, was $e")
            check(rig.control.entries.getValue("f0").acked.isEmpty(), "nothing was acknowledged")
        }
    }

    test("a chunk damaged in transit is rejected and sent again") {
        withRig(64 * KB, mapOf("/a.bin" to randomBytes(6 * 64 * KB, 40))) { rig ->
            val flaky = FlakyPeer(WirePeer(rig.receiver())).also { it.corruptChunks += 3 }
            val summary = runSuspend { rig.sender(flaky).run() }
            checkEquals(1, summary.filesVerified, "verified")
            checkEquals(6L, summary.chunksSent, "6 chunks acknowledged")
            checkEquals(7, flaky.seen, "one chunk needed a second attempt")
            check(rig.received("/a.bin")!!.contentEquals(rig.originals.getValue("/a.bin")), "content")
        }
    }

    test("a link that always damages chunks fails after three attempts instead of looping") {
        withRig(64 * KB, mapOf("/a.bin" to randomBytes(2 * 64 * KB, 41))) { rig ->
            val flaky = FlakyPeer(WirePeer(rig.receiver())).also { it.corruptAlways = true }
            val e = expectThrows("always corrupt") { runSuspend { rig.sender(flaky).run() } }
            check(e is TransferException, "expected TransferException, was $e")
            checkEquals(3, flaky.seen, "three attempts, no more")
        }
    }

    test("a source file that changed after the scan fails verification after three tries, others still succeed") {
        withRig(64 * KB, mapOf("/changed.bin" to randomBytes(3 * 64 * KB, 50), "/fine.bin" to randomBytes(100_000, 51))) { rig ->
            File(rig.src, "changed.bin").writeBytes(randomBytes(3 * 64 * KB, 999)) // same size, different content
            val summary = runSuspend { rig.sender(WirePeer(rig.receiver())).run() }
            checkEquals(1, summary.filesVerified, "fine.bin verified")
            checkEquals(1, summary.filesFailed, "changed.bin failed")
            checkEquals("failed", rig.control.entries.getValue("f0").state, "backend state")
            checkEquals(3, rig.control.entries.getValue("f0").attempts, "three attempts")
            checkEquals(3, summary.rounds, "three rounds, then stop")
        }
    }

    test("missing, resized and unsafe-path files are reported failed and the rest carry on") {
        val files = mapOf(
            "/gone.bin" to randomBytes(1000, 60),
            "/resized.bin" to randomBytes(1000, 61),
            "/../evil.bin" to randomBytes(1000, 62),
            "/ok.bin" to randomBytes(1000, 63),
        )
        withRig(64 * KB, files.filterKeys { !it.startsWith("/..") }) { rig ->
            rig.control.entries["x"] = FakeControlPlane.Entry("x", "/../evil.bin", 1000, "0".repeat(64), 1)
            File(rig.src, "gone.bin").delete()
            File(rig.src, "resized.bin").writeBytes(randomBytes(1500, 64))
            val summary = runSuspend { rig.sender(WirePeer(rig.receiver())).run() }
            checkEquals(1, summary.filesVerified, "ok.bin verified")
            checkEquals(3, summary.filesFailed, "three failures")
            checkEquals("file unreadable", rig.control.entries.getValue("f0").failReason, "gone")
            checkEquals("file changed since scan", rig.control.entries.getValue("f1").failReason, "resized")
            checkEquals("file unreadable", rig.control.entries.getValue("x").failReason, "unsafe path")
        }
    }

    // ---------- the receiver against a hostile sender ----------

    test("receiver refuses a file whose path escapes the folder, and writes nothing outside it") {
        withRig(64 * KB, mapOf("/a.bin" to randomBytes(10, 70))) { rig ->
            val receiver = rig.receiver()
            for (evil in listOf("/../../evil.txt", "/ok/../../evil.txt")) {
                val sealed = rig.crypto.encrypt(FileMeta(evil, 10).encode(), metaAad("f0"))
                val reply = runSuspend { receiver.handle(Frame.FileStart("f0", sealed)) }
                check(reply is Reply.Reject && !reply.retryable, "path '$evil' should be refused for good")
            }
            check(!File(rig.dst.parentFile, "evil.txt").exists(), "nothing written outside the folder")
        }
    }

    test("receiver refuses details sealed with another key, chunks in the wrong place, and unannounced files") {
        withRig(64 * KB, mapOf("/a.bin" to randomBytes(3 * 64 * KB, 71))) { rig ->
            val receiver = rig.receiver()
            val stranger = AesGcmChunkCrypto(randomBytes(32, 72))
            val forged = stranger.encrypt(FileMeta("/a.bin", 3L * 64 * KB).encode(), metaAad("f0"))
            val r1 = runSuspend { receiver.handle(Frame.FileStart("f0", forged)) }
            check(r1 is Reply.Reject && !r1.retryable, "details from a stranger")

            val chunk = randomBytes(64 * KB, 73)
            val hash = com.axiss.migration.engine.jvm.JvmSha256.sha256Hex(chunk)
            val r2 = runSuspend { receiver.handle(Frame.Chunk("f0", 0, hash, rig.crypto.encrypt(chunk, chunkAad("f0", 0)))) }
            check(r2 is Reply.Reject && "not announced" in r2.reason, "chunk before the file was announced")

            runSuspend { receiver.handle(Frame.FileStart("f0", rig.crypto.encrypt(FileMeta("/a.bin", 3L * 64 * KB).encode(), metaAad("f0")))) }
            val moved = rig.crypto.encrypt(chunk, chunkAad("f0", 1)) // sealed for position 1, delivered as position 2
            val r3 = runSuspend { receiver.handle(Frame.Chunk("f0", 2, hash, moved)) }
            check(r3 is Reply.Reject && r3.retryable, "a chunk moved to another position")
            val r4 = runSuspend { receiver.handle(Frame.Chunk("f0", 3, hash, rig.crypto.encrypt(chunk, chunkAad("f0", 3)))) }
            check(r4 is Reply.Reject && !r4.retryable, "index past the end of the file")
            val r5 = runSuspend { receiver.handle(Frame.Chunk("f0", 0, "0".repeat(64), rig.crypto.encrypt(chunk, chunkAad("f0", 0)))) }
            check(r5 is Reply.Reject && "hash" in r5.reason, "hash that does not match the data")
            check(rig.control.entries.getValue("f0").acked.isEmpty(), "none of the bad chunks was acknowledged")
        }
    }
}

fun registerPairing() {
    test("confirmation code: same on both phones, six digits, different for a swapped key") {
        val a = SessionKeyPair.generate(); val b = SessionKeyPair.generate(); val mitm = SessionKeyPair.generate()
        val ka = a.deriveSessionKey(b.publicKeyBase64, "p"); val kb = b.deriveSessionKey(a.publicKeyBase64, "p")
        val c = SessionKeyPair.confirmationCode(ka)
        check(c.length == 6 && c.all { it.isDigit() }, "six digits, was $c")
        checkEquals(c, SessionKeyPair.confirmationCode(kb), "both phones")
        // An attacker who replaced b's key with their own gives a a different key, so the codes differ.
        check(SessionKeyPair.confirmationCode(a.deriveSessionKey(mitm.publicKeyBase64, "p")) != c, "swapped key shows a different code")
    }
}

fun registerIncomingJob() {
    val me = "dev-new"
    fun job(id: String, target: String?, status: String, at: String) = com.axiss.migration.engine.JobBrief(id, target, status, at)
    test("incoming job: finds the approved job aimed at this phone") {
        val got = com.axiss.migration.engine.pickIncomingJob(listOf(job("a", me, "approved", "2026-12-26T01:00:00Z")), me)
        check(got?.id == "a") { "expected job a, got $got" }
    }
    test("incoming job: ignores jobs for other phones and jobs not yet approved") {
        val jobs = listOf(job("other", "dev-else", "approved", "2026-12-26T02:00:00Z"), job("scan", me, "planned", "2026-12-26T02:00:00Z"),
            job("done", me, "completed", "2026-12-26T02:00:00Z"), job("nul", null, "approved", "2026-12-26T02:00:00Z"))
        check(com.axiss.migration.engine.pickIncomingJob(jobs, me) == null) { "should wait until the old phone approves" }
    }
    test("incoming job: newest matching job wins, and one already transferring still counts") {
        val jobs = listOf(job("old", me, "approved", "2026-12-25T10:00:00Z"), job("new", me, "transferring", "2026-12-26T01:00:00Z"))
        check(com.axiss.migration.engine.pickIncomingJob(jobs, me)?.id == "new")
    }
}

fun registerLongTransfer() {
    test("sign-in renewal: many threads refused at once renew only once") {
        var renewals = 0
        val s = com.axiss.migration.engine.jvm.TokenSession(com.axiss.migration.engine.jvm.Tokens("a1", "r1")) { r ->
            check(r == "r1") { "a refresh token was used twice" }
            renewals++; Thread.sleep(20); com.axiss.migration.engine.jvm.Tokens("a2", "r2")
        }
        val got = java.util.Collections.synchronizedList(mutableListOf<String>())
        val threads = (1..8).map { Thread { got.add(s.renewAfter("a1")) } }
        threads.forEach { it.start() }; threads.forEach { it.join() }
        check(renewals == 1 && got.size == 8 && got.all { it == "a2" }) { "renewals=$renewals got=$got" }
    }
    test("phone address: picks Wi-Fi over others and never mobile data, VPN or public addresses") {
        fun ip(s: String) = java.net.InetAddress.getByName(s)
        fun pick(c: List<Pair<String, java.net.InetAddress>>) = com.axiss.migration.engine.jvm.pickLanAddress(c)
        check(pick(listOf("rmnet0" to ip("10.1.2.3"), "eth0" to ip("192.168.5.5"), "wlan0" to ip("192.168.1.20"))) == "192.168.1.20")
        check(pick(listOf("wlan0" to ip("192.168.1.20"), "p2p0" to ip("192.168.49.1"))) == "192.168.49.1")
        check(pick(listOf("rmnet0" to ip("10.1.2.3"), "tun0" to ip("10.8.0.2"), "wlan0" to ip("8.8.8.8"), "wlan1" to ip("fe80::1"))) == null)
    }
}
