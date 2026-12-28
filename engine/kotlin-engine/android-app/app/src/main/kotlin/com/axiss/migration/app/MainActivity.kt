package com.axiss.migration.app

// UNVERIFIED: never compiled or run. Plain screens for the whole flow so it can be proven on two real phones.
import android.Manifest
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.os.Environment
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import com.axiss.migration.engine.*
import com.axiss.migration.engine.jvm.*
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import java.io.File
import java.security.Security
import java.util.Base64

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        addPairingCryptoForOlderAndroid()
        setContent { MaterialTheme { FlowScreen { startForegroundService(it) } } }
    }
}

/** Android has the pairing key exchange (X25519) built in only from version 13, and the old phone is often older than that. */
private fun addPairingCryptoForOlderAndroid() {
    if (Build.VERSION.SDK_INT >= 33) return
    Security.removeProvider("BC") // Android's own cut-down copy has the same name and lacks X25519
    Security.addProvider(org.bouncycastle.jce.provider.BouncyCastleProvider()) // last in line, so everything else is unchanged
}

private enum class Step { SIGN_IN, ROLE, PAIR_SOURCE, PAIR_TARGET, CONFIRM, WAIT_JOB, REVIEW, TRANSFER }

@Composable
fun FlowScreen(startService: (Intent) -> Unit) {
    val ctx = LocalContext.current
    val scope = remember { CoroutineScope(Dispatchers.IO) }
    val serviceStatus by TransferService.status.collectAsState()

    var step by remember { mutableStateOf(Step.SIGN_IN) }
    var message by remember { mutableStateOf("") }
    var api by remember { mutableStateOf("https://api.example.com/api") }
    var email by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    var client by remember { mutableStateOf<HttpControlPlane?>(null) }
    var isSource by remember { mutableStateOf(true) }
    var deviceId by remember { mutableStateOf("") }
    var pairingCode by remember { mutableStateOf("") }
    var session by remember { mutableStateOf<PairedSession?>(null) }
    var jobId by remember { mutableStateOf("") }
    var peerHost by remember { mutableStateOf("") }
    var share by remember { mutableStateOf<ShareResult?>(null) }
    var sharePin by remember { mutableStateOf(true) }
    var shareDays by remember { mutableStateOf(7) }
    var planCounts by remember { mutableStateOf<Map<String, Int>>(emptyMap()) }
    var examples by remember { mutableStateOf<Map<String, List<String>>>(emptyMap()) }

    val perms = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {}
    fun fail(e: Exception) { message = e.message ?: e.javaClass.simpleName }
    fun launch(block: suspend () -> Unit) { scope.launch { try { block() } catch (e: Exception) { fail(e) } } }

    Column(Modifier.safeDrawingPadding().padding(16.dp).fillMaxWidth().verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("Data migration", style = MaterialTheme.typography.headlineSmall)
        when (step) {
            Step.SIGN_IN -> {
                OutlinedTextField(api, { api = it }, label = { Text("Backend API URL") }, modifier = Modifier.fillMaxWidth())
                OutlinedTextField(email, { email = it }, label = { Text("Email") }, modifier = Modifier.fillMaxWidth())
                OutlinedTextField(password, { password = it }, label = { Text("Password") }, visualTransformation = PasswordVisualTransformation(), modifier = Modifier.fillMaxWidth())
                Button(onClick = {
                    launch {
                        val c = HttpControlPlane(api); c.login(email, password)
                        val st = android.os.StatFs(Environment.getDataDirectory().path)
                        deviceId = c.registerDevice(Build.MODEL, st.availableBytes, st.totalBytes)
                        client = c; step = Step.ROLE; message = ""
                    }
                }) { Text("Sign in") }
            }
            Step.ROLE -> {
                Text("Is this the old phone (files leave) or the new phone (files arrive)?")
                Button(onClick = {
                    isSource = true; launch { session = null; val sp = SourcePairing(client!!, deviceId); pairingCode = sp.start().code; step = Step.PAIR_SOURCE
                        session = sp.awaitSession(); step = Step.CONFIRM } }) { Text("Old phone") }
                Button(onClick = { isSource = false; step = Step.PAIR_TARGET }) { Text("New phone") }
            }
            Step.PAIR_SOURCE -> Text("Tell the new phone this code (valid 5 minutes): $pairingCode")
            Step.PAIR_TARGET -> {
                OutlinedTextField(pairingCode, { pairingCode = it }, label = { Text("Code shown on the old phone") }, modifier = Modifier.fillMaxWidth())
                Button(onClick = { launch { session = TargetPairing(client!!, deviceId).claim(pairingCode); step = Step.CONFIRM; message = "" } }) { Text("Pair") }
            }
            Step.CONFIRM -> {
                Text("Check that BOTH phones show this number:", style = MaterialTheme.typography.titleMedium)
                Text(session!!.confirmationCode, style = MaterialTheme.typography.displayMedium)
                Text("If the numbers differ, press No. Someone may be interfering.")
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = {
                        if (isSource) step = Step.REVIEW
                        else { step = Step.WAIT_JOB; message = ""
                            launch { // the old phone scans and approves; this phone finds the job by itself, no job id to type
                                while (jobId.isEmpty() && step == Step.WAIT_JOB) {
                                    pickIncomingJob(client!!.listJobs(), deviceId)?.let { jobId = it.id; step = Step.TRANSFER }
                                    if (jobId.isEmpty()) kotlinx.coroutines.delay(2000)
                                }
                            } }
                    }) { Text("Yes, they match") }
                    OutlinedButton(onClick = { session = null; step = Step.ROLE; message = "Pairing cancelled" }) { Text("No") }
                }
            }
            Step.WAIT_JOB -> Text("Waiting for the old phone to scan and approve the plan...")
            Step.REVIEW -> { // old phone: scan, then show what will happen before anything is sent
                Button(onClick = {
                    perms.launch(buildList {
                        if (Build.VERSION.SDK_INT >= 33) { add(Manifest.permission.POST_NOTIFICATIONS); add(Manifest.permission.NEARBY_WIFI_DEVICES); add(Manifest.permission.READ_MEDIA_IMAGES); add(Manifest.permission.READ_MEDIA_VIDEO) }
                        else { add(Manifest.permission.ACCESS_COARSE_LOCATION); add(Manifest.permission.ACCESS_FINE_LOCATION); add(Manifest.permission.READ_EXTERNAL_STORAGE) }
                    }.toTypedArray())
                }) { Text("Grant permissions") }
                if (jobId.isEmpty()) Button(onClick = {
                    launch {
                        val c = client!!
                        val info = c.get(session!!.pairingId)
                        jobId = c.createJob(deviceId, info.targetDeviceIdOrThrow())
                        message = "Scanning files..."
                        val root = Environment.getExternalStorageDirectory()
                        val s = Scanner(JvmFileLister(root), JvmFileHasher(root), c, ::guessMime).run(jobId)
                        message = "Scanned ${s.files} files."
                        planCounts = c.planSummary(jobId)
                    }
                }) { Text("Scan and make a plan") }
                else {
                    Text("Plan", style = MaterialTheme.typography.titleMedium)
                    val labels = mapOf("transfer" to "Will be copied", "skip" to "Left behind by policy", "block" to "Blocked by policy",
                        "pending_approval" to "Need an admin to approve", "duplicates" to "Exact duplicates (only one copy moves)",
                        "near_duplicates" to "Look-alike photos (review)", "stale" to "Not opened for 2+ years", "large" to "Over 1 GB", "junk" to "Junk or empty")
                    for ((k, label) in labels) {
                        val n = planCounts[k] ?: continue
                        if (n == 0) continue
                        Text("$label: $n")
                        TextButton(onClick = { launch { examples = examples + (k to client!!.planExamples(jobId, k)) } }) { Text("show examples") }
                        examples[k]?.forEach { Text("  $it", style = MaterialTheme.typography.bodySmall) }
                    }
                    Button(onClick = { launch { client!!.approveAndStart(jobId); step = Step.TRANSFER; message = "" } }) { Text("Approve plan and start") }
                }
            }
            Step.TRANSFER -> {
                fun startTransfer(host: String) {
                    val key = Base64.getEncoder().encodeToString(session!!.sessionKey)
                    val root = if (isSource) Environment.getExternalStorageDirectory() else ctx.getExternalFilesDir(null)!!
                    TransferService.client = client
                    ctx.startService(Intent(ctx, TransferService::class.java).putExtra("role", if (isSource) "send" else "receive")
                        .putExtra("job", jobId).putExtra("host", host).putExtra("key", key).putExtra("root", root.path))
                }
                if (isSource) OutlinedTextField(peerHost, { peerHost = it }, label = { Text("New phone's address (leave empty to find it automatically)") }, modifier = Modifier.fillMaxWidth())
                Button(onClick = {
                    launch {
                        if (isSource) {
                            val host = peerHost.ifBlank { client!!.receiverAddress(jobId).orEmpty() }
                            if (host.isEmpty()) message = "Press Start receiving on the new phone first."
                            else { message = ""; startTransfer(host) }
                        } else {
                            val host = localLanAddress()
                            if (host == null) message = "Put both phones on the same Wi-Fi, then try again."
                            else { client!!.publishReceiverAddress(jobId, host); message = "This phone is at $host"; startTransfer("") }
                        }
                    }
                }) { Text(if (isSource) "Send now" else "Start receiving") }
                Text(serviceStatus)
                if (isSource && serviceStatus.startsWith("Done")) {
                    Divider()
                    Text("Audit report", style = MaterialTheme.typography.titleMedium)
                    Button(onClick = { launch { message = "Job " + client!!.finish(jobId) + ". Report is ready." } }) { Text("Finish job and build report") }
                    Row { Checkbox(sharePin, { sharePin = it }); Text("Protect the link with a PIN (recommended)") }
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        for (d in listOf(1, 7, 30)) FilterChip(shareDays == d, { shareDays = d }, { Text(if (d == 1) "1 day" else "$d days") })
                    }
                    Button(onClick = { launch { share = client!!.createShare(jobId, shareDays, sharePin) } }) { Text("Share report") }
                    share?.let { sh ->
                        Text("Link (expires ${sh.expiresAt.take(10)}):")
                        Text(sh.link, style = MaterialTheme.typography.bodySmall)
                        sh.pin?.let { Text("PIN: $it", style = MaterialTheme.typography.headlineSmall)
                            Text("Shown once. Send the PIN by a different channel from the link, for example call or message it separately. Five wrong tries lock the link.") }
                        Button(onClick = {
                            // Only the link goes into the share sheet. The PIN stays on screen so it is never sent together with it.
                            ctx.startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND).setType("text/plain")
                                .putExtra(Intent.EXTRA_TEXT, "Migration audit report: ${sh.link}"), "Share link"))
                        }) { Text("Send link") }
                    }
                }
            }
        }
        if (message.isNotEmpty()) Text(message)
    }
}

// Small helpers the screen needs (see HttpControlPlane).
private fun PairingInfo.targetDeviceIdOrThrow(): String = targetDeviceId ?: throw ControlPlaneException("the new phone has not paired yet")
