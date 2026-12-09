package com.axiss.migration.engine.android

// UNVERIFIED: written against the Android WifiP2pManager API but never compiled or run
// (no Android SDK in the build sandbox). Test on two real phones before relying on it.
//
// Manifest permissions: ACCESS_WIFI_STATE, CHANGE_WIFI_STATE, INTERNET, ACCESS_FINE_LOCATION (Android 12 and older),
// NEARBY_WIFI_DEVICES with usesPermissionFlags="neverForLocation" (Android 13+).
// Run the sender/receiver from a foreground service (type dataSync) so the OS does not stop it.

import android.annotation.SuppressLint
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.net.wifi.p2p.WifiP2pConfig
import android.net.wifi.p2p.WifiP2pDevice
import android.net.wifi.p2p.WifiP2pInfo
import android.net.wifi.p2p.WifiP2pManager
import com.axiss.migration.engine.ConnectionLostException

/** What the app needs from a Wi-Fi Direct connection: the address to dial, and whether this phone listens or dials. */
class DirectConnection(val isGroupOwner: Boolean, val groupOwnerHost: String)

class WifiDirectLink(private val context: Context) {
    private val manager = context.getSystemService(Context.WIFI_P2P_SERVICE) as WifiP2pManager
    private val channel = manager.initialize(context, context.mainLooper, null)

    /** Finds nearby phones. [onPeers] is called with each updated list. Call [stopDiscovery] when done. */
    @SuppressLint("MissingPermission")
    fun discover(onPeers: (List<WifiP2pDevice>) -> Unit, onError: (String) -> Unit): AutoCloseable {
        val receiver = object : BroadcastReceiver() {
            @SuppressLint("MissingPermission")
            override fun onReceive(c: Context, i: Intent) {
                if (i.action == WifiP2pManager.WIFI_P2P_PEERS_CHANGED_ACTION) {
                    manager.requestPeers(channel) { onPeers(it.deviceList.toList()) }
                }
            }
        }
        context.registerReceiver(receiver, IntentFilter(WifiP2pManager.WIFI_P2P_PEERS_CHANGED_ACTION))
        manager.discoverPeers(channel, object : WifiP2pManager.ActionListener {
            override fun onSuccess() {}
            override fun onFailure(reason: Int) = onError("discovery failed (code $reason)")
        })
        return AutoCloseable {
            runCatching { context.unregisterReceiver(receiver) }
            manager.stopPeerDiscovery(channel, null)
        }
    }

    /** Connects to [deviceAddress]. The user accepts a prompt on the other phone. Pairing codes in our backend still apply on top. */
    @SuppressLint("MissingPermission")
    fun connect(deviceAddress: String, onConnected: (DirectConnection) -> Unit, onError: (ConnectionLostException) -> Unit) {
        val config = WifiP2pConfig().apply { this.deviceAddress = deviceAddress }
        manager.connect(channel, config, object : WifiP2pManager.ActionListener {
            override fun onSuccess() {
                manager.requestConnectionInfo(channel) { info: WifiP2pInfo ->
                    if (info.groupFormed && info.groupOwnerAddress != null) {
                        onConnected(DirectConnection(info.isGroupOwner, info.groupOwnerAddress.hostAddress!!))
                    } else onError(ConnectionLostException("group was not formed"))
                }
            }
            override fun onFailure(reason: Int) = onError(ConnectionLostException("connect failed (code $reason)"))
        })
    }

    fun disconnect() = manager.removeGroup(channel, null)
}

// Usage once connected (receiving phone is usually the group owner, but either can be):
//   receiver phone: TcpPeerServer(Receiver(...)).serve()           // listen on the port, tell the other side the port
//   sender phone:   TcpPeer.connect(conn.groupOwnerHost, port)     // when the sender is not the group owner
// If the sender is the group owner, the receiver dials the sender's address instead; swap roles of who listens.
