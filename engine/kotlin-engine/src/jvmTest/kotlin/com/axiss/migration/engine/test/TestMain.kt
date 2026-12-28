package com.axiss.migration.engine.test

import kotlin.system.exitProcess

fun main() {
    registerAll()
    registerTcp()
    registerScan()
    registerPairing()
    registerIncomingJob()
    registerLongTransfer()
    var failed = 0
    for ((name, body) in tests) {
        try {
            body()
            println("PASS  $name")
        } catch (t: Throwable) {
            failed++
            println("FAIL  $name\n      ${t::class.simpleName}: ${t.message}")
        }
    }
    println("\n${tests.size - failed} passed, $failed failed")
    if (failed > 0) exitProcess(1)
}
