plugins {
    id("com.android.application") version "8.7.2" apply false
    id("org.jetbrains.kotlin.android") version "2.0.21" apply false
    // Chaquopy 把 CPython 和 pip 包打进 APK，Python 代码零改动。
    // 插件 id 是 com.chaquo.python（早期版本写作 com.chaquo.android，Maven Central 上不存在该坐标）。
    id("com.chaquo.python") version "16.1.0" apply false
}
