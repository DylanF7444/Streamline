import java.io.File

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
    id("org.jetbrains.kotlin.kapt")
}
android {
    namespace = "org.personalhub.metrics"
    compileSdk = 36
    defaultConfig {
        applicationId = "org.personalhub.metrics"
        minSdk = 28
        targetSdk = 35
        versionCode = 39
        versionName = "0.15.0"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }
    packaging { resources.excludes.add("META-INF/versions/9/OSGI-INF/MANIFEST.MF") }
    buildFeatures { compose = true }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    sourceSets.getByName("test").resources.srcDir("../../../contracts")
    sourceSets.getByName("main").assets.srcDir("../../../contracts")
    testOptions { unitTests.isReturnDefaultValues = true }
}
dependencies {
    implementation(platform("androidx.compose:compose-bom:2025.04.01"))
    implementation("androidx.compose.material3:material3")
    implementation("androidx.activity:activity-compose:1.10.1")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.9.0")
    implementation("androidx.health.connect:connect-client:1.1.0")
    implementation("androidx.room:room-runtime:2.7.1")
    implementation("androidx.room:room-ktx:2.7.1")
    kapt("androidx.room:room-compiler:2.7.1")
    implementation("androidx.work:work-runtime-ktx:2.10.1")
    implementation("androidx.documentfile:documentfile:1.0.1")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("org.bouncycastle:bcprov-jdk18on:1.80")
    implementation("com.fasterxml.jackson.core:jackson-core:2.21.5")
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")
    androidTestImplementation("androidx.test.ext:junit:1.3.0")
    androidTestImplementation("androidx.test:runner:1.7.0")
    androidTestImplementation("androidx.test.espresso:espresso-core:3.7.0")
    androidTestImplementation(platform("androidx.compose:compose-bom:2025.04.01"))
    androidTestImplementation("androidx.compose.ui:ui-test-junit4")
}

// These tests reset private databases. Refuse physical devices before AGP installs or removes apps.
tasks.configureEach {
    if (name.startsWith("connected") && name.endsWith("AndroidTest")) {
        doFirst {
            val adb = File(android.sdkDirectory, if (System.getProperty("os.name").startsWith("Windows")) "platform-tools/adb.exe" else "platform-tools/adb")
            val process = ProcessBuilder(adb.absolutePath, "devices").redirectErrorStream(true).start()
            val output = process.inputStream.bufferedReader().readText()
            check(process.waitFor() == 0) { "Cannot verify Android test devices." }
            val serials = output.lineSequence().map { it.trim().split(Regex("\\s+")) }
                .filter { it.size >= 2 && it[1] == "device" }.map { it[0] }.toList()
            check(serials.all { it.startsWith("emulator-") }) {
                "Connected Android tests reset app data. A physical phone is connected. Use explicit emulator adb installation and instrumentation."
            }
        }
    }
}
