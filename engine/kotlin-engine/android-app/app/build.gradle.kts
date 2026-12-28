plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}
android {
    namespace = "com.axiss.migration.app"
    compileSdk = 35
    defaultConfig { applicationId = "com.axiss.migration"; minSdk = 26; targetSdk = 35; versionCode = 1; versionName = "0.1" }
    buildFeatures { compose = true }
    compileOptions { sourceCompatibility = JavaVersion.VERSION_17; targetCompatibility = JavaVersion.VERSION_17 }
    kotlinOptions { jvmTarget = "17" }
    sourceSets["main"].kotlin.srcDirs(
        "../../src/commonMain/kotlin", "../../src/jvmMain/kotlin", "../../src/androidMain/kotlin")
}
dependencies {
    implementation(platform("androidx.compose:compose-bom:2024.10.01"))
    implementation("androidx.compose.material3:material3")
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.8.7")
    implementation("org.bouncycastle:bcprov-jdk18on:1.87") // pairing on Android 12 and older, see MainActivity
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")
}
