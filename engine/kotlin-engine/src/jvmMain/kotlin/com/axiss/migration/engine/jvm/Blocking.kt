package com.axiss.migration.engine.jvm

import java.util.concurrent.CountDownLatch
import kotlin.coroutines.Continuation
import kotlin.coroutines.EmptyCoroutineContext
import kotlin.coroutines.startCoroutine

/** Runs a suspend block to completion on the calling thread. The engine's JVM pieces use blocking I/O, so they never really suspend. */
internal fun <T> runBlockingCompat(block: suspend () -> T): T {
    var result: Result<T>? = null
    val latch = CountDownLatch(1)
    block.startCoroutine(Continuation(EmptyCoroutineContext) { result = it; latch.countDown() })
    latch.await()
    return result!!.getOrThrow()
}
