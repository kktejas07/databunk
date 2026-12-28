package com.axiss.migration.app

// UNVERIFIED on Android. Same logic as the JVM test client that passed end to end, but using HttpURLConnection + org.json.
import com.axiss.migration.engine.*
import com.axiss.migration.engine.jvm.TokenSession
import com.axiss.migration.engine.jvm.Tokens
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

class ShareResult(val link: String, val pin: String?, val expiresAt: String)

class HttpControlPlane(private val base: String) : ControlPlane, ManifestApi, PairingApi {
    private var session: TokenSession? = null

    private fun call(method: String, path: String, body: String? = null, auth: Boolean = true): JSONObject = JSONObject(callText(method, path, body, auth))

    private fun callText(method: String, path: String, body: String? = null, auth: Boolean = true): String {
        val signedIn = if (auth) session ?: throw ControlPlaneException("please sign in") else null
        val used = signedIn?.access()
        var reply = send(method, path, body, used)
        // The access token expires after 30 minutes, long before a big transfer is done: renew and try once more.
        if (reply.first == 401 && used != null) reply = send(method, path, body, signedIn!!.renewAfter(used))
        if (reply.first !in 200..299) throw ControlPlaneException("backend said ${reply.first}")
        return reply.second
    }

    private fun send(method: String, path: String, body: String?, token: String?): Pair<Int, String> {
        val c = URL("$base$path").openConnection() as HttpURLConnection
        try {
            c.requestMethod = method
            c.connectTimeout = 10_000; c.readTimeout = 30_000
            if (token != null) c.setRequestProperty("Authorization", "Bearer $token")
            if (body != null) {
                c.doOutput = true
                c.setRequestProperty("Content-Type", "application/json")
                c.outputStream.use { it.write(body.toByteArray()) }
            }
            val code = c.responseCode
            return code to (if (code in 200..299) c.inputStream else c.errorStream)?.bufferedReader()?.readText().orEmpty()
        } catch (e: IOException) {
            throw ControlPlaneException("backend unreachable", e)
        } finally { c.disconnect() }
    }

    override suspend fun uploadManifest(jobId: String, entries: List<ManifestEntry>, final: Boolean) {
        val arr = org.json.JSONArray()
        for (e in entries) arr.put(JSONObject().put("path", e.path).put("size", e.size).put("sha256", e.sha256).apply {
            e.mime?.let { put("mime", it) }
            e.modifiedAtMillis?.let { put("modified_at", java.time.Instant.ofEpochMilli(it).toString()) }
            e.accessedAtMillis?.let { put("accessed_at", java.time.Instant.ofEpochMilli(it).toString()) }
        })
        call("POST", "/jobs/$jobId/manifest", JSONObject().put("files", arr).put("final", final).toString())
    }

    private fun info(j: JSONObject) = PairingInfo(j.getString("pairing_id"), j.optString("status", "claimed"),
        j.optString("source_public_key").ifEmpty { null }.takeIf { !j.isNull("source_public_key") },
        j.optString("target_public_key").ifEmpty { null }.takeIf { !j.isNull("target_public_key") }, j.optBoolean("expired"), j.optString("target_device_id").ifEmpty { null }.takeIf { !j.isNull("target_device_id") })
    override suspend fun create(sourceDeviceId: String, publicKey: String): PairingStarted {
        val j = call("POST", "/pairings", JSONObject().put("source_device_id", sourceDeviceId).put("public_key", publicKey).toString())
        return PairingStarted(j.getString("pairing_id"), j.getString("code"))
    }
    override suspend fun claim(code: String, targetDeviceId: String, publicKey: String) =
        info(call("POST", "/pairings/claim", JSONObject().put("code", code).put("target_device_id", targetDeviceId).put("public_key", publicKey).toString()))
    override suspend fun get(pairingId: String) = info(call("GET", "/pairings/$pairingId"))

    override suspend fun resume(jobId: String): ResumeState {
        val j = call("GET", "/jobs/$jobId/resume?limit=500")
        val arr = j.getJSONArray("files")
        val files = (0 until arr.length()).map { i ->
            val o = arr.getJSONObject(i); val m = o.getJSONArray("missing")
            ResumeFile(o.getString("file_id"), o.getString("path"), o.getLong("size"), o.getString("sha256"),
                o.getInt("chunk_count"), (0 until m.length()).map { m.getInt(it) })
        }
        return ResumeState(j.getString("status"), j.getInt("remaining_files"), files)
    }
    override suspend fun ackChunk(jobId: String, fileId: String, index: Int) { call("POST", "/jobs/$jobId/files/$fileId/chunks", """{"index":$index}""") }
    override suspend fun completeFile(jobId: String, fileId: String, targetSha256: String): FileOutcome =
        when (call("POST", "/jobs/$jobId/files/$fileId/complete", """{"target_sha256":"$targetSha256"}""").getString("state")) {
            "verified" -> FileOutcome.VERIFIED; "retry" -> FileOutcome.RETRY; else -> FileOutcome.FAILED
        }
    override suspend fun failFile(jobId: String, fileId: String, reason: String) {
        call("POST", "/jobs/$jobId/files/$fileId/fail", JSONObject().put("reason", reason).toString())
    }

    // ---- account, device and job steps used by the app screens (UNVERIFIED) ----
    fun login(email: String, password: String) {
        val j = call("POST", "/auth/login", JSONObject().put("email", email).put("password", password).toString(), auth = false)
        session = TokenSession(Tokens(j.getString("access_token"), j.getString("refresh_token"))) { refresh ->
            val r = call("POST", "/auth/refresh", JSONObject().put("refresh_token", refresh).toString(), auth = false)
            Tokens(r.getString("access_token"), r.getString("refresh_token"))
        }
    }
    /** The new phone says where it is listening, and the old phone reads it, so nobody types an address. */
    fun publishReceiverAddress(jobId: String, host: String) { call("POST", "/jobs/$jobId/receiver", JSONObject().put("host", host).toString()) }
    fun receiverAddress(jobId: String): String? = call("GET", "/jobs/$jobId").let { if (it.isNull("receiver_host")) null else it.optString("receiver_host").ifEmpty { null } }
    fun registerDevice(name: String, freeBytes: Long, totalBytes: Long): String =
        call("POST", "/devices", JSONObject().put("name", name).put("platform", "android").put("storage_total", totalBytes).put("storage_free", freeBytes).toString()).getString("id")
    fun createJob(sourceDevice: String, targetDevice: String): String =
        call("POST", "/jobs", JSONObject().put("source_device_id", sourceDevice).put("target_type", "device").put("target_device_id", targetDevice)
            .put("transport", "wifi_direct").put("chunk_size", 8 * 1024 * 1024).toString()).getString("id")
    /** Returns a one-line summary of what the plan will do. The user must approve it before anything is sent. */
    fun analyze(jobId: String): String {
        val sum = call("POST", "/jobs/$jobId/analyze").getJSONObject("summary")
        return "Will transfer ${sum.getJSONObject("transfer").getInt("files")} files, skip ${sum.getJSONObject("skip").getInt("files")}"
    }
    /** Full summary of the plan: counts per decision and per flag, so the user sees what will move and what stays behind. */
    fun planSummary(jobId: String): Map<String, Int> {
        val sum = call("POST", "/jobs/$jobId/analyze").getJSONObject("summary")
        return buildMap {
            for (k in listOf("transfer", "skip", "block", "pending_approval")) sum.optJSONObject(k)?.let { put(k, it.getInt("files")) }
            for (k in listOf("duplicates", "near_duplicates", "stale", "large", "junk")) put(k, sum.optInt(k))
        }
    }
    /** A few example files for one flag (duplicate, near_duplicate, stale, large, junk) or decision (skip, block, pending_approval). */
    fun planExamples(jobId: String, key: String, limit: Int = 5): List<String> {
        val q = if (key in listOf("skip", "block", "pending_approval")) "decision=$key" else "flag=${key.removeSuffix("s").replace("duplicate", "duplicate")}"
        val files = call("GET", "/jobs/$jobId/plan?$q&limit=$limit").getJSONArray("files")
        return (0 until files.length()).map { val f = files.getJSONObject(it); "${f.getString("path")}  (${f.getLong("size") / 1024} KB)" }
    }
    /** Closes the job and builds the audit report. Returns the final status, e.g. completed or completed_with_errors. */
    fun finish(jobId: String): String = call("POST", "/jobs/$jobId/finish").getString("status")

    /** Makes a read-only report link. With [requirePin] the server also returns a one-time PIN: send it by a different channel from the link. */
    fun createShare(jobId: String, days: Int, requirePin: Boolean): ShareResult {
        val j = call("POST", "/jobs/$jobId/report/share", JSONObject().put("days", days).put("require_pin", requirePin).toString())
        val u = URL(base)
        val origin = "${u.protocol}://${u.host}${if (u.port != -1) ":" + u.port else ""}"
        return ShareResult(origin + j.getString("html_url"), j.optString("pin").ifEmpty { null }.takeIf { !j.isNull("pin") }, j.getString("expires_at"))
    }
    /** The jobs in this workspace, newest first. The new phone uses this to find the job meant for it, so nobody types a job id. */
    fun listJobs(): List<JobBrief> {
        val a = org.json.JSONArray(callText("GET", "/jobs"))
        return (0 until a.length()).map { val j = a.getJSONObject(it)
            JobBrief(j.getString("id"), j.optString("target_device_id").ifEmpty { null }.takeIf { !j.isNull("target_device_id") }, j.getString("status"), j.optString("created_at")) }
    }
    fun approveAndStart(jobId: String) { call("POST", "/jobs/$jobId/approve"); call("POST", "/jobs/$jobId/start") }
}
