# Keep Shizuku AIDL and UserService classes
-keep class com.memcard.android.shizuku.** { *; }
-keep class moe.shizuku.** { *; }
-keep class rikka.shizuku.** { *; }
-keepattributes *Annotation*,Signature,InnerClasses,EnclosingMethod
-keepclassmembers class * implements android.os.Parcelable {
    public static final ** CREATOR;
}
