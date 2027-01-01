package org.personalhub.metrics

import android.content.Context
import android.os.SystemClock
import android.os.ParcelFileDescriptor
import android.provider.DocumentsContract
import androidx.documentfile.provider.DocumentFile
import java.io.ByteArrayOutputStream

internal class SyncV2SliceComplete : RuntimeException()
internal class SyncV2Missing : RuntimeException()

internal interface SyncV2ObjectReader {
    fun read(id: String, limit: Int = SyncV2Wire.FILE_BYTES): ByteArray
}

internal class SyncV2Budget(val allowed: () -> Boolean) {
    private val deadline = SystemClock.elapsedRealtime() + 30_000
    var bytes = 0L; private set
    fun check(reserve: Int = 0) {
        check(allowed()) { "Sync permissions changed" }
        if (SystemClock.elapsedRealtime() >= deadline || bytes + reserve > 32L * 1024 * 1024) throw SyncV2SliceComplete()
    }
    fun charge(count: Int) { bytes += count; check() }
}

/** Exact names/URIs and actual-byte bounds; no replacement/rename assumption. */
internal class SyncV2Documents(private val context: Context, val root: DocumentFile,
                               private val budget: SyncV2Budget) : SyncV2ObjectReader {
    fun children(directory: DocumentFile, limit: Int = 1000): List<DocumentFile> {
        budget.check()
        val uri = DocumentsContract.buildChildDocumentsUriUsingTree(directory.uri, DocumentsContract.getDocumentId(directory.uri))
        return requireNotNull(context.contentResolver.query(uri, arrayOf(DocumentsContract.Document.COLUMN_DOCUMENT_ID), null, null, null)).use { rows ->
            val files = mutableListOf<DocumentFile>()
            while(rows.moveToNext()) {
                budget.check(); require(files.size < limit) { "Sync directory exceeds its bounded catalog size" }
                val child = DocumentsContract.buildDocumentUriUsingTree(directory.uri, rows.getString(0))
                files.add(requireNotNull(DocumentFile.fromSingleUri(context, child)))
            }; files
        }
    }
    fun directory(parent: DocumentFile, name: String, create: Boolean): DocumentFile? {
        budget.check(); require(name.matches(Regex("[a-z0-9.-]{1,80}")))
        val matching = children(parent).filter { it.name == name }
        require(matching.size <= 1)
        if (matching.isNotEmpty()) return matching.single().also { require(it.isDirectory) }
        if (!create) return null
        val uri = requireNotNull(DocumentsContract.createDocument(context.contentResolver, parent.uri, DocumentsContract.Document.MIME_TYPE_DIR, name))
        val created = requireNotNull(DocumentFile.fromSingleUri(context, uri))
        budget.check(); require(created.name == name && created.isDirectory)
        require(children(parent).count { it.name == name } == 1)
        return created
    }
    private fun target(id: String, create: Boolean): Pair<DocumentFile?, DocumentFile?> {
        SyncV2Wire.id(id)
        val bucket = directory(root, id.take(2), create) ?: return null to null
        val matches = children(bucket).filter { it.name == "$id.object" }
        require(matches.size <= 1)
        return bucket to matches.firstOrNull()?.also { require(it.isFile) }
    }
    override fun read(id: String, limit: Int): ByteArray {
        budget.check(limit)
        val document = target(id, false).second ?: throw SyncV2Missing()
        return readDocument(document, limit).also { require(it.isNotEmpty()) }
    }
    private fun readDocument(document: DocumentFile, limit: Int): ByteArray {
        budget.check()
        return requireNotNull(context.contentResolver.openInputStream(document.uri)).use { input ->
            val output = ByteArrayOutputStream(); val buffer = ByteArray(8192)
            while (true) {
                budget.check(buffer.size); val count = input.read(buffer)
                if (count < 0) break
                budget.charge(count)
                require(output.size() + count <= limit)
                output.write(buffer, 0, count)
            }; output.toByteArray()
        }
    }
    fun create(id: String, bytes: ByteArray) {
        require(bytes.isNotEmpty() && bytes.size <= SyncV2Wire.FILE_BYTES)
        budget.check(bytes.size)
        val (bucket, existing) = target(id, true)
        val document = existing ?: requireNotNull(DocumentFile.fromSingleUri(context, requireNotNull(DocumentsContract.createDocument(context.contentResolver, requireNotNull(bucket).uri, "application/octet-stream", "$id.object")))).also {
            require(it.name == "$id.object")
            require(children(requireNotNull(bucket)).count { child -> child.name == "$id.object" } == 1)
        }
        val prefix = if (existing == null) byteArrayOf() else readDocument(document, bytes.size)
        require(prefix.size <= bytes.size && prefix.indices.all { prefix[it] == bytes[it] }) { "Immutable sync object diverged" }
        if (prefix.size < bytes.size) {
            budget.check()
            // rw never truncates the existing object. Seek capability is checked
            // by the actual descriptor; unsupported providers retain the prefix.
            val descriptor = requireNotNull(context.contentResolver.openFileDescriptor(document.uri, "rw"))
            ParcelFileDescriptor.AutoCloseOutputStream(descriptor).use { output ->
                output.channel.position(prefix.size.toLong())
                var offset = prefix.size
                while (offset < bytes.size) {
                    val count = minOf(64 * 1024, bytes.size - offset); budget.check(count)
                    output.write(bytes, offset, count); offset += count; budget.charge(count)
                }
                output.flush(); output.fd.sync()
            }
        }
        require(read(id, bytes.size).contentEquals(bytes)) { "Immutable sync readback failed" }
    }
    data class Entry(val uri: android.net.Uri, val size: Long)
    /** Names and sizes from one provider query; a folder of daily files needs no per-file lookup. */
    fun entries(limit: Int = 10_000): Map<String, Entry> {
        budget.check()
        val uri = DocumentsContract.buildChildDocumentsUriUsingTree(root.uri, DocumentsContract.getDocumentId(root.uri))
        val columns = arrayOf(DocumentsContract.Document.COLUMN_DOCUMENT_ID, DocumentsContract.Document.COLUMN_DISPLAY_NAME, DocumentsContract.Document.COLUMN_SIZE)
        return requireNotNull(context.contentResolver.query(uri, columns, null, null, null)).use { rows ->
            val result = mutableMapOf<String, Entry>()
            while(rows.moveToNext()) {
                budget.check(); require(result.size < limit) { "Upload folder exceeds its bounded catalog size" }
                val name = rows.getString(1) ?: continue
                require(result.put(name, Entry(DocumentsContract.buildDocumentUriUsingTree(root.uri, rows.getString(0)), rows.getLong(2))) == null)
            }; result
        }
    }
    /** Write [parts] from [position] and end the file there. Returns only after a size check. */
    fun write(name: String, existing: Entry?, position: Long, parts: Sequence<ByteArray>) {
        budget.check()
        val uri = existing?.uri ?: requireNotNull(DocumentsContract.createDocument(context.contentResolver, root.uri, "application/octet-stream", name)).also {
            require(DocumentFile.fromSingleUri(context, it)?.name == name) { "Upload file name was changed by its folder" }
        }
        val descriptor = requireNotNull(context.contentResolver.openFileDescriptor(uri, "rw"))
        ParcelFileDescriptor.AutoCloseOutputStream(descriptor).use { output ->
            output.channel.position(position)
            var end = position
            for(part in parts) { budget.check(part.size); output.write(part); end += part.size; budget.charge(part.size) }
            if(output.channel.size() > end) output.channel.truncate(end)
            output.flush(); output.fd.sync()
            require(output.channel.size() == end) { "Upload file was not saved completely" }
        }
    }
    fun registrations(limit: Int = 64): List<String> {
        require(limit in 1..4096)
        val result = mutableListOf<String>()
        for (bucket in children(root, 256)) {
            budget.check(); require(bucket.isDirectory && bucket.name?.matches(Regex("[a-f0-9]{2}")) == true)
            for (file in children(bucket, 8192)) {
                val name = requireNotNull(file.name)
                if(!name.matches(Regex("[a-f0-9]{32}\\.object")) || !name.startsWith(requireNotNull(bucket.name)) || !file.isFile) continue
                result.add(name.removeSuffix(".object")); require(result.size <= limit)
            }
        }; return result.sorted()
    }
}
