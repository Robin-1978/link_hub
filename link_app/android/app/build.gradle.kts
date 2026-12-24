import java.util.Properties

plugins {
    id("com.android.application")
    // The Flutter Gradle Plugin must be applied after the Android and Kotlin Gradle plugins.
    id("dev.flutter.flutter-gradle-plugin")
}

// Keep the signing identity outside the checkout, independent of device certificates.
val signingFile = providers.environmentVariable("LINK_ANDROID_KEY_PROPERTIES")
    .orNull?.let { rootProject.file(it) } ?: rootProject.file("key.properties")
val signing = Properties()
if (signingFile.isFile) {
    signingFile.inputStream().use { signing.load(it) }
    for (field in listOf("storeFile", "storePassword", "keyAlias", "keyPassword")) {
        require(!signing.getProperty(field).isNullOrBlank()) { "Missing signing field: $field" }
    }
}

android {
    namespace = "dev.linkhub.link_app"
    compileSdk = flutter.compileSdkVersion
    ndkVersion = flutter.ndkVersion

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    defaultConfig {
        applicationId = "dev.linkhub.link_app"
        minSdk = 29
        targetSdk = flutter.targetSdkVersion
        versionCode = flutter.versionCode
        versionName = flutter.versionName
    }

    if (signingFile.isFile) {
        val releaseKey = signingConfigs.create("release") {
            storeFile = signingFile.parentFile.resolve(signing.getProperty("storeFile"))
            storePassword = signing.getProperty("storePassword")
            keyAlias = signing.getProperty("keyAlias")
            keyPassword = signing.getProperty("keyPassword")
        }
        buildTypes.getByName("release").signingConfig = releaseKey
    }
}

tasks.matching { it.name == "preReleaseBuild" }.configureEach {
    doFirst {
        check(signingFile.isFile) {
            "Set LINK_ANDROID_KEY_PROPERTIES or supply android/key.properties before building a release."
        }
    }
}

kotlin {
    compilerOptions {
        jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17
    }
}

flutter {
    source = "../.."
}
