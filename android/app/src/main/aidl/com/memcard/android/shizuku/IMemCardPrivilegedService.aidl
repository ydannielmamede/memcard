package com.memcard.android.shizuku;

import android.os.ParcelFileDescriptor;
import com.memcard.android.shizuku.FileEntryParcel;
import com.memcard.android.shizuku.IMemCardSessionCallback;

interface IMemCardPrivilegedService {
    int getUid();
    int getPid();
    boolean isRootAvailable();
    List<FileEntryParcel> listDirectory(String path, int offset, int limit);
    FileEntryParcel statPath(String path);
    ParcelFileDescriptor openReadPipe(String path);
    ParcelFileDescriptor openWriteAtomicPipe(String path, String tmpSuffix, boolean preserveOwner);
    boolean commitAtomicWrite(String tmpPath, String finalPath, boolean preserveOwner);
    boolean abortAtomicWrite(String tmpPath);
    boolean forceStopPackage(String packageName);
    boolean setWatchedUids(in int[] uids, in String[] packageNames, boolean enabled);
    void registerSessionCallback(IMemCardSessionCallback callback);
    void unregisterSessionCallback();
    void destroy();
}
