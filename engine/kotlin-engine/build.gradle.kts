// NOT BUILT OR TESTED: the sandbox cannot download Gradle plugins or dependencies.
// The sources were compiled and tested with the Kotlin 2.0.21 compiler directly (see README).
plugins { kotlin("multiplatform") version "2.0.21" }

kotlin {
    jvm()
    androidTarget() // add the Android Gradle plugin and namespace when you create the Android app module
    sourceSets {
        val commonMain by getting
        val jvmMain by getting
        val jvmTest by getting
    }
}
