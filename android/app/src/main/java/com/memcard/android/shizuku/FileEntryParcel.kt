package com.memcard.android.shizuku

import android.os.Parcelable
import kotlinx.parcelize.Parcelize

@Parcelize
data class FileEntryParcel(
    val name: String,
    val path: String,
    val isDirectory: Boolean,
    val sizeBytes: Long,
    val lastModifiedMs: Long,
    val uid: Int = -1,
    val gid: Int = -1,
    val mode: Int = -1,
) : Parcelable
