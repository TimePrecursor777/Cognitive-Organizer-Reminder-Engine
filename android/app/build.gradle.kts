plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

android {
    namespace = "com.timeprecursor.core"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.timeprecursor.core"
        minSdk = 26
        targetSdk = 35
        versionCode = 1
        versionName = "0.1"
    }

    // One fixed key, so each new APK installs over the last one and keeps your pairing.
    // It's only for installing on your own phone, never for the Play Store.
    signingConfigs {
        create("core") {
            storeFile = file("core-phone.keystore")
            storePassword = "corephone"
            keyAlias = "core"
            keyPassword = "corephone"
        }
    }

    buildTypes {
        debug {
            signingConfig = signingConfigs.getByName("core")
        }
        release {
            isMinifyEnabled = false
            signingConfig = signingConfigs.getByName("core")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
    buildFeatures {
        compose = true
    }
}

dependencies {
    val composeBom = platform("androidx.compose:compose-bom:2024.12.01")
    implementation(composeBom)
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-core")
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.work:work-runtime-ktx:2.10.0")
}
