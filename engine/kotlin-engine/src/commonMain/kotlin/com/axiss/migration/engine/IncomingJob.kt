package com.axiss.migration.engine

/** The few fields of a job the new phone needs to decide whether it is the one meant for this phone. */
data class JobBrief(val id: String, val targetDeviceId: String?, val status: String, val createdAt: String)

/** Job states in which the old phone has approved the plan and the new phone may start receiving. */
val RECEIVABLE_STATUSES = setOf("approved", "transferring")

/**
 * Picks the job the old phone made for this phone, so the person never types a job id.
 * Only jobs aimed at this device and already approved count. If several match, the newest wins.
 * Returns null while the old phone is still scanning or the person has not approved yet.
 */
fun pickIncomingJob(jobs: List<JobBrief>, myDeviceId: String): JobBrief? =
    jobs.filter { it.targetDeviceId == myDeviceId && it.status in RECEIVABLE_STATUSES }.maxByOrNull { it.createdAt }
