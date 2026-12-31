package org.personalhub.metrics

import android.content.Context
import java.io.File

/** Count every private replication incarnation, including quarantined old stores. */
internal object SyncV2Storage {
    fun used(context: Context): Long {
        val names = context.databaseList().filter { it.startsWith("personal-hub-sync-v2-") && it.endsWith(".db") }
        require(names.size <= 64) { "Private replication storage needs review" }
        return names.sumOf { name ->
            val path = context.getDatabasePath(name)
            path.length() + File(path.path + "-wal").length() + File(path.path + "-journal").length()
        }
    }
}
