package com.axiss.migration.app

// UNVERIFIED: never compiled or run on a device.
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import com.axiss.migration.engine.*
import com.axiss.migration.engine.jvm.*
import kotlinx.coroutines.*
import java.io.File
import java.util.Base64

/** Runs a transfer in the foreground so Android does not stop it. Android 15 limits dataSync services to about 6 hours in 24, so the job must be able to resume. */
class TransferService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    companion object {
        val status = kotlinx.coroutines.flow.MutableStateFlow("Idle")
        /** The signed-in client, shared with the screens so there is one sign-in to renew. Not passed through the Intent. */
        @Volatile var client: HttpControlPlane? = null
    }

    override fun onBind(i: Intent?): IBinder? = null

    override fun onStartCommand(i: Intent, flags: Int, startId: Int): Int {
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel("transfer", "Transfers", NotificationManager.IMPORTANCE_LOW))
        val n = Notification.Builder(this, "transfer").setContentTitle("Migrating files").setSmallIcon(android.R.drawable.stat_sys_download).build()
        if (Build.VERSION.SDK_INT >= 29) startForeground(1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC) else startForeground(1, n)

        val role = i.getStringExtra("role")!!          // "send" or "receive"
        val control = client ?: run { status.value = "Please sign in again"; stopSelf(); return START_NOT_STICKY }
        val job = i.getStringExtra("job")!!
        val chunk = i.getIntExtra("chunk", 8 * 1024 * 1024)
        val crypto = AesGcmChunkCrypto(Base64.getDecoder().decode(i.getStringExtra("key")!!))
        val root = File(i.getStringExtra("root")!!)
        val port = i.getIntExtra("port", 47600)

        scope.launch {
            try {
                if (role == "receive") {
                    val receiver = Receiver(job, control, crypto, JvmSha256, JvmSinkFactory(root), chunk)
                    status.value = "Waiting for the other phone on port $port"
                    TcpPeerServer(receiver, port).use { it.serve { s -> status.value = s } }
                } else {
                    status.value = "Connecting"
                    TcpPeer.connect(i.getStringExtra("host")!!, port).use { peer ->
                        val s = Sender(job, control, peer, JvmSourceResolver(root), crypto, JvmSha256, chunk).run()
                        status.value = "Done: ${s.filesVerified} verified, ${s.filesFailed} failed"
                    }
                }
            } catch (e: ConnectionLostException) { status.value = "Connection lost: tap Resume. ${e.message}" }
            catch (e: Exception) { status.value = "Stopped: ${e.message}" }
            stopSelf()
        }
        return START_NOT_STICKY
    }

    override fun onDestroy() { scope.cancel() }
}
