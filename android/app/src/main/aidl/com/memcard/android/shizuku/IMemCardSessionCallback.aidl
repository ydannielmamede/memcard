package com.memcard.android.shizuku;

interface IMemCardSessionCallback {
    oneway void onGameForeground(int uid, String packageName);
    oneway void onGameBackgroundOrGone(int uid, String packageName);
}
