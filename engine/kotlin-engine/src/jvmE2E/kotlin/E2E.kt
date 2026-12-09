package com.axiss.migration.engine.e2e

import com.axiss.migration.engine.*
import com.axiss.migration.engine.jvm.*
import com.axiss.migration.engine.test.*
import com.google.gson.JsonObject
import com.google.gson.JsonParser
import java.io.File
import java.net.URI
import java.net.http.HttpClient
import java.net.http.HttpRequest
import java.net.http.HttpResponse
import java.security.SecureRandom

/** Test-only HTTP client for the backend's jobs API (java.net.http + Gson). Production would use Ktor. */
class HttpControlPlane(private val base: String, private val token: String) : ControlPlane, ManifestApi, PairingApi {
    private val http = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).build()

    private fun call(method: String, path: String, body: String? = null): JsonObject {
        val b = HttpRequest.newBuilder(URI("$base$path")).header("Authorization", "Bearer $token")
            .header("Content-Type", "application/json")
            .method(method, if (body == null) HttpRequest.BodyPublishers.noBody() else HttpRequest.BodyPublishers.ofString(body))
        val r = try { http.send(b.build(), HttpResponse.BodyHandlers.ofString()) } catch (e: java.io.IOException) {
            throw ControlPlaneException("backend unreachable", e)
        }
        if (r.statusCode() !in 200..299) throw ControlPlaneException("backend said ${r.statusCode()}: ${r.body()}")
        return JsonParser.parseString(r.body()).asJsonObject
    }

    override suspend fun uploadManifest(jobId: String, entries: List<ManifestEntry>, final: Boolean) {
        val arr = com.google.gson.JsonArray()
        for (e in entries) arr.add(JsonObject().also {
            it.addProperty("path", e.path); it.addProperty("size", e.size); it.addProperty("sha256", e.sha256)
            e.mime?.let { m -> it.addProperty("mime", m) }
            e.modifiedAtMillis?.let { t -> it.addProperty("modified_at", java.time.Instant.ofEpochMilli(t).toString()) }
            e.accessedAtMillis?.let { t -> it.addProperty("accessed_at", java.time.Instant.ofEpochMilli(t).toString()) }
        })
        call("POST", "/jobs/$jobId/manifest", JsonObject().also { it.add("files", arr); it.addProperty("final", final) }.toString())
    }

    private fun info(j: JsonObject) = PairingInfo(j["pairing_id"].asString, j["status"]?.asString ?: "claimed",
        j["source_public_key"]?.takeIf { !it.isJsonNull }?.asString, j["target_public_key"]?.takeIf { !it.isJsonNull }?.asString,
        j["expired"]?.asBoolean ?: false, j["target_device_id"]?.takeIf { !it.isJsonNull }?.asString)

    override suspend fun create(sourceDeviceId: String, publicKey: String): PairingStarted {
        val j = call("POST", "/pairings", JsonObject().also { it.addProperty("source_device_id", sourceDeviceId); it.addProperty("public_key", publicKey) }.toString())
        return PairingStarted(j["pairing_id"].asString, j["code"].asString)
    }
    override suspend fun claim(code: String, targetDeviceId: String, publicKey: String): PairingInfo =
        info(call("POST", "/pairings/claim", JsonObject().also { it.addProperty("code", code); it.addProperty("target_device_id", targetDeviceId); it.addProperty("public_key", publicKey) }.toString()))
    override suspend fun get(pairingId: String): PairingInfo = info(call("GET", "/pairings/$pairingId"))

    override suspend fun resume(jobId: String): ResumeState {
        val j = call("GET", "/jobs/$jobId/resume?limit=500")
        val files = j["files"].asJsonArray.map {
            val o = it.asJsonObject
            ResumeFile(o["file_id"].asString, o["path"].asString, o["size"].asLong, o["sha256"].asString,
                o["chunk_count"].asInt, o["missing"].asJsonArray.map { m -> m.asInt })
        }
        return ResumeState(j["status"].asString, j["remaining_files"].asInt, files)
    }

    override suspend fun ackChunk(jobId: String, fileId: String, index: Int) {
        call("POST", "/jobs/$jobId/files/$fileId/chunks", """{"index":$index}""")
    }

    override suspend fun completeFile(jobId: String, fileId: String, targetSha256: String): FileOutcome {
        val j = call("POST", "/jobs/$jobId/files/$fileId/complete", """{"target_sha256":"$targetSha256"}""")
        return when (j["state"].asString) {
            "verified" -> FileOutcome.VERIFIED
            "retry" -> FileOutcome.RETRY
            else -> FileOutcome.FAILED
        }
    }

    override suspend fun failFile(jobId: String, fileId: String, reason: String) {
        call("POST", "/jobs/$jobId/files/$fileId/fail", JsonObject().also { it.addProperty("reason", reason) }.toString())
    }
}

fun main(args: Array<String>) {
    if (args.firstOrNull() == "scan") {
        val s = JsonParser.parseString(File("/tmp/e2e/setup.json").readText()).asJsonObject
        val root = File(s["src"].asString)
        val api = HttpControlPlane(s["base"].asString, s["token"].asString)
        val sum = runSuspend { Scanner(JvmFileLister(root), JvmFileHasher(root), api, ::guessMime, batchSize = 2).run(s["job"].asString) }
        println("scan: files=${sum.files} bytes=${sum.bytes} batches=${sum.batches} skipped=${sum.skippedUnreadable}")
        return
    }
    val s = JsonParser.parseString(File("/tmp/e2e/setup.json").readText()).asJsonObject
    val chunk = s["chunk"].asInt
    val control = HttpControlPlane(s["base"].asString, s["token"].asString)
    val job = s["job"].asString
    // Real pairing through the backend: the old phone shows a code, the new phone enters it, both derive the same key.
    val srcPair = SourcePairing(control, s["src_device"].asString)
    val code = runSuspend { srcPair.start() }.code
    val dstSession = runSuspend { TargetPairing(control, s["dst_device"].asString).claim(code) }
    val srcSession = runSuspend { srcPair.awaitSession(maxPolls = 3, pause = {}) }
    check(srcSession.sessionKey.contentEquals(dstSession.sessionKey), "both phones must derive the same key")
    check(srcSession.confirmationCode == dstSession.confirmationCode, "confirmation codes must match")
    println("pairing: both phones show confirmation code ${srcSession.confirmationCode}")
    val crypto = AesGcmChunkCrypto(srcSession.sessionKey)
    fun receiver() = Receiver(job, control, crypto, JvmSha256, JvmSinkFactory(File(s["dst"].asString)), chunk)
    fun sender(p: Peer) = Sender(job, control, p, JvmSourceResolver(File(s["src"].asString)), crypto, JvmSha256, chunk)

    // Run 1: the cable is unplugged on chunk 12, and chunk 5 is damaged in transit.
    val r1 = receiver()
    val srv1 = TcpPeerServer(r1, bind = "127.0.0.1"); Thread { srv1.serve() }.apply { isDaemon = true }.start()
    val flaky = FlakyPeer(TcpPeer.connect("127.0.0.1", srv1.port)).also { it.dropAtChunk = 12; it.corruptChunks += 5 }
    try {
        runSuspend { sender(flaky).run() }
        error("expected the cable drop")
    } catch (e: ConnectionLostException) {
        println("run 1: link dropped as planned (${e.message}); ${flaky.seen} chunks attempted")
    }
    r1.close(); srv1.close()

    // Run 2: a new sender and receiver, as after an app restart.
    val srv2 = TcpPeerServer(receiver(), bind = "127.0.0.1"); Thread { srv2.serve() }.apply { isDaemon = true }.start()
    val sum = TcpPeer.connect("127.0.0.1", srv2.port).use { runSuspend { sender(it).run() } }
    srv2.close()
    println("run 2: verified=${sum.filesVerified} failed=${sum.filesFailed} chunks=${sum.chunksSent} bytes=${sum.bytesSent} rounds=${sum.rounds}")
    check(sum.filesFailed == 0 && sum.filesVerified in 1..5, "unexpected result")
}
