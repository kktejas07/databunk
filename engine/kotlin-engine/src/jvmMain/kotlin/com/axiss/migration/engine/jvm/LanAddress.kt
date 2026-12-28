package com.axiss.migration.engine.jvm

import java.net.Inet4Address
import java.net.InetAddress
import java.net.NetworkInterface

/**
 * The address the other phone should connect to: a private IPv4 address on Wi-Fi Direct, Wi-Fi, hotspot or cable.
 * Mobile-data and VPN interfaces are left out, because the other phone cannot reach them.
 */
fun pickLanAddress(candidates: List<Pair<String, InetAddress>>): String? {
    val order = listOf("p2p", "wlan", "swlan", "ap", "eth", "en", "rndis", "usb")
    fun rank(name: String) = order.indexOfFirst { name.startsWith(it) }
    return candidates
        .filter { (name, a) -> a is Inet4Address && a.isSiteLocalAddress && rank(name) >= 0 }
        .minByOrNull { (name, _) -> rank(name) }
        ?.second?.hostAddress
}

fun localLanAddress(): String? = pickLanAddress(
    NetworkInterface.getNetworkInterfaces().toList()
        .filter { it.isUp && !it.isLoopback }
        .flatMap { nic -> nic.inetAddresses.toList().map { nic.name to it } })
