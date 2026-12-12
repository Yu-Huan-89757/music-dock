import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python")
}

/**
 * Python 源码不复制进仓库：构建前把仓库根目录的 musicdock/ 和 web/ 同步到
 * app 目录下，APK 里跑的就是桌面端那份代码，不产生第二份副本。
 *
 * 用显式的 Sync 任务而不是依赖 Chaquopy 的 sourceSets DSL：不同版本的写法
 * 有差异，任务方式在任何版本下行为一致，出问题也一眼能看出是没同步。
 */
val syncPython by tasks.registering(Sync::class) {
    from(rootProject.file("../musicdock")) { into("musicdock") }
    into(layout.projectDirectory.dir("src/main/python"))
}

val syncWeb by tasks.registering(Sync::class) {
    from(rootProject.file("../web"))
    into(layout.projectDirectory.dir("src/main/assets/web"))
}

android {
    namespace = "com.ruic.musicdock"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.ruic.musicdock"
        // MediaStore 的 IS_PENDING / RELATIVE_PATH 和无权限写入都是 API 29 起才有，
        // 再往下就要退回 WRITE_EXTERNAL_STORAGE 和路径直写，复杂度不划算。
        minSdk = 29
        targetSdk = 35
        versionCode = 1
        versionName = "1.0.0"

        ndk {
            abiFilters += listOf("arm64-v8a")
        }
    }

    buildTypes {
        debug {
            applicationIdSuffix = ".debug"
        }
        release {
            isMinifyEnabled = false
            // keystore.properties 存在才签名，否则产出未签名包
            readSigningConfig()?.let { signingConfig = it }
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }

    packaging {
        jniLibs {
            // Chaquopy 的 .so 需要 16KB 页对齐，别让 AGP 重新压缩
            useLegacyPackaging = false
        }
    }

    sourceSets {
        getByName("main") {
            // assets/web 由 syncWeb 生成；python/ 由 syncPython 生成
            assets.srcDir(layout.projectDirectory.dir("src/main/assets"))
        }
    }
}

chaquopy {
    defaultConfig {
        // 版本号必须和实际打进 APK 的 CPython 一致
        version = "3.11"
        pip {
            // FastAPI 0.126 起强制要求 pydantic>=2.7，0.125 是仍允许 v1 的最高版本。
            install("fastapi>=0.115,<0.126")
            install("uvicorn>=0.30,<1")
            install("httpx>=0.27,<1")
            install("mutagen>=1.47,<2")
            // 必须用 pydantic 1.x：2.x 依赖 pydantic-core（Rust 扩展），
            // PyPI 从未发布 Android wheel，Chaquopy 会回退到源码编译并失败。
            // 1.10 有 py3-none-any 纯 Python wheel，可直接装。
            // api.py 只用到 BaseModel / Field，两个大版本 API 一致。
            install("pydantic>=1.10,<2")
        }
    }
}

// Chaquopy 的源码合并任务直接读取 src/main/python，必须让它显式依赖 syncPython，
// 否则 Gradle 会报「隐式依赖」错误（顺序不确定时可能打包到空目录）。
tasks.matching { it.name.startsWith("merge") && it.name.endsWith("PythonSources") }
    .configureEach { dependsOn(syncPython) }

tasks.named("preBuild").configure {
    dependsOn(syncPython, syncWeb)
}

/**
 * 只有仓库里放了 keystore.properties 才创建签名配置，否则 release 走未签名包。
 * 类型用 AGP 的 DSL 接口（com.android.build.api.dsl.SigningConfig）。
 */
fun readSigningConfig(): com.android.build.api.dsl.ApkSigningConfig? {
    val propsFile = rootProject.file("keystore.properties")
    if (!propsFile.exists()) return null
    val props = Properties().apply { propsFile.inputStream().use { load(it) } }
    val storePath = props.getProperty("storeFile") ?: return null
    // 顶层函数不在 android {} 的接收者作用域内，必须显式走 android.signingConfigs
    return android.signingConfigs.create("release") {
        storeFile = rootProject.file(storePath)
        storePassword = props.getProperty("storePassword")
        keyAlias = props.getProperty("keyAlias")
        keyPassword = props.getProperty("keyPassword")
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.activity:activity-ktx:1.9.3")
    implementation("androidx.webkit:webkit:1.12.0")

    // 原生播放器：熄屏、后台、锁屏控制都由 Media3 的 MediaSessionService 托管
    implementation("androidx.media3:media3-exoplayer:1.4.1")
    implementation("androidx.media3:media3-session:1.4.1")
    // MediaController 的监听器用 Guava 的 directExecutor，必须显式依赖
    implementation("com.google.guava:guava:33.3.1-android")

    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")
}
