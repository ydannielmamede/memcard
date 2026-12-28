package com.memcard.android.domain.policy

object GlobMatcher {
    fun matchesAny(relPath: String, globs: List<String>): Boolean {
        val norm = relPath.replace('\\', '/').trimStart('/')
        return globs.any { glob -> matches(norm, glob.trim()) }
    }

    fun filterPaths(
        relPaths: List<String>,
        includeGlobs: List<String>,
        excludeGlobs: List<String>,
    ): List<String> {
        val includes = includeGlobs.map { it.trim() }.filter { it.isNotEmpty() }.ifEmpty { listOf("**/*") }
        val excludes = excludeGlobs.map { it.trim() }.filter { it.isNotEmpty() }
        return relPaths.filter { path ->
            val norm = path.replace('\\', '/').trimStart('/')
            val fileName = norm.substringAfterLast('/')
            val included = includes.any { g ->
                matches(norm, g) || (!g.contains('/') && matches(fileName, g))
            }
            val excluded = excludes.any { g ->
                matches(norm, g) || (!g.contains('/') && matches(fileName, g))
            }
            included && !excluded
        }
    }

    fun matches(path: String, glob: String): Boolean {
        if (glob.isEmpty()) return false
        val normPath = path.replace('\\', '/')
        val normGlob = glob.replace('\\', '/')
        val regex = globToRegex(normGlob)
        return regex.matches(normPath)
    }

    private fun globToRegex(glob: String): Regex {
        val sb = StringBuilder("^")
        var i = 0
        while (i < glob.length) {
            val ch = glob[i]
            when (ch) {
                '*' -> {
                    if (i + 1 < glob.length && glob[i + 1] == '*') {
                        if (i + 2 < glob.length && glob[i + 2] == '/') {
                            sb.append("(?:.*/)?")
                            i += 3
                            continue
                        }
                        sb.append(".*")
                        i += 2
                        continue
                    }
                    sb.append("[^/]*")
                }
                '?' -> sb.append("[^/]")
                '[' -> {
                    val end = glob.indexOf(']', i + 1)
                    if (end > i + 1) {
                        val content = glob.substring(i + 1, end).replace("\\", "\\\\")
                        sb.append("[").append(content).append("]")
                        i = end + 1
                        continue
                    }
                    sb.append("\\[")
                }
                '.', '(', ')', '+', '|', '^', '$', '{', '}', '\\' -> {
                    sb.append('\\').append(ch)
                }
                else -> sb.append(ch)
            }
            i++
        }
        sb.append("$")
        return Regex(sb.toString(), RegexOption.IGNORE_CASE)
    }
}
