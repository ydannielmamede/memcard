# Preserva bindings UniFFI e JNA em builds release
-keep class uniffi.memcard_core.** { *; }
-keep class com.sun.jna.** { *; }
-keep class * implements com.sun.jna.** { *; }
