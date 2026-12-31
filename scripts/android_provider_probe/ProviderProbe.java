package org.personalhub.syncprobe;

import android.content.Context;
import android.content.pm.ProviderInfo;
import android.database.Cursor;
import android.net.Uri;
import android.content.UriPermission;
import android.provider.DocumentsContract;
import android.os.Looper;
import android.os.ParcelFileDescriptor;
import java.lang.reflect.Method;
import java.lang.reflect.Field;
import java.io.InputStream;
import java.io.OutputStream;
import java.io.FileNotFoundException;
import java.util.UUID;
import java.nio.charset.StandardCharsets;
import java.util.List;
import org.json.JSONArray;
import org.json.JSONObject;

/** Separate run-as process; writes only explicitly requested synthetic scratch data. */
public final class ProviderProbe {
    private static final String PACKAGE = "org.personalhub.metrics";
    private static String stage = "initializing";

    private static Context targetContext() throws Exception {
        Looper.prepareMainLooper();
        Class<?> activityThread = Class.forName("android.app.ActivityThread");
        stage = "system_context";
        Object thread = activityThread.getMethod("systemMain").invoke(null);
        Method method = activityThread.getMethod("getSystemContext");
        Context system = (Context) method.invoke(thread);
        stage = "package_context";
        Context packageContext = system.createPackageContext(PACKAGE, 0);
        // createPackageContext inherits the shell/system operation package. Build
        // a root app context for this same UID so attribution names the real app.
        Field packageInfo = packageContext.getClass().getDeclaredField("mPackageInfo");
        packageInfo.setAccessible(true);
        Class<?> loadedApk = Class.forName("android.app.LoadedApk");
        Method create = packageContext.getClass().getDeclaredMethod("createAppContext", activityThread, loadedApk);
        create.setAccessible(true);
        return (Context) create.invoke(null, thread, packageInfo.get(packageContext));
    }

    private static JSONObject metadata(Context context, Uri document) throws Exception {
        try (Cursor cursor = context.getContentResolver().query(document,
                new String[] { DocumentsContract.Document.COLUMN_DISPLAY_NAME,
                    DocumentsContract.Document.COLUMN_MIME_TYPE,
                    DocumentsContract.Document.COLUMN_FLAGS,
                    DocumentsContract.Document.COLUMN_SIZE }, null, null, null)) {
            if (cursor == null || !cursor.moveToFirst()) throw new FileNotFoundException();
            JSONObject result = new JSONObject();
            result.put("name", cursor.getString(0));
            result.put("mime", cursor.getString(1));
            result.put("flags", cursor.getLong(2));
            result.put("size", cursor.isNull(3) ? -1L : cursor.getLong(3));
            return result;
        }
    }

    private static byte[] synthetic(int size) {
        byte[] expected = new byte[size];
        for (int index = 0; index < size; index++) expected[index] = (byte) (index * 17 + 3);
        return expected;
    }

    private static boolean roundtrip(Context context, Uri document, int size) throws Exception {
        try (OutputStream stream = context.getContentResolver().openOutputStream(document, "w")) {
            if (stream == null) throw new IllegalStateException();
            stream.write(synthetic(size));
            stream.flush();
        }
        return matches(context, document, size);
    }

    private static boolean matches(Context context, Uri document, int size) throws Exception {
        return matchesBytes(context, document, synthetic(size));
    }

    private static boolean resumeImmutable(Context context, Uri document, byte[] expected) throws Exception {
        int prefix = 0;
        try (InputStream input = context.getContentResolver().openInputStream(document)) {
            if (input == null) throw new IllegalStateException();
            byte[] buffer = new byte[8192];
            int count;
            while ((count = input.read(buffer)) >= 0) {
                if (prefix + count > expected.length) return false;
                for (int index = 0; index < count; index++) {
                    if (buffer[index] != expected[prefix + index]) return false;
                }
                prefix += count;
            }
        }
        if (prefix < expected.length) {
            ParcelFileDescriptor descriptor = context.getContentResolver().openFileDescriptor(document, "rw");
            if (descriptor == null) throw new IllegalStateException();
            try (ParcelFileDescriptor.AutoCloseOutputStream output = new ParcelFileDescriptor.AutoCloseOutputStream(descriptor)) {
                output.getChannel().position(prefix);
                for (int offset = prefix; offset < expected.length;) {
                    int count = Math.min(65536, expected.length - offset);
                    output.write(expected, offset, count);
                    offset += count;
                }
                output.flush(); output.getFD().sync();
            }
        }
        return matchesBytes(context, document, expected);
    }

    private static boolean matchesBytes(Context context, Uri document, byte[] expected) throws Exception {
        int size = expected.length;
        try (InputStream stream = context.getContentResolver().openInputStream(document)) {
            if (stream == null) throw new IllegalStateException();
            byte[] buffer = new byte[8192];
            int offset = 0;
            while (true) {
                int count = stream.read(buffer);
                if (count < 0) break;
                if (offset + count > size) return false;
                for (int index = 0; index < count; index++) {
                    if (buffer[index] != expected[offset + index]) return false;
                }
                offset += count;
            }
            return offset == size;
        }
    }

    private static Uri findChild(Context context, Uri parent, String name) throws Exception {
        Uri children = DocumentsContract.buildChildDocumentsUriUsingTree(parent, DocumentsContract.getDocumentId(parent));
        Uri result = null;
        int count = 0;
        try (Cursor cursor = context.getContentResolver().query(children,
                new String[] { DocumentsContract.Document.COLUMN_DOCUMENT_ID,
                    DocumentsContract.Document.COLUMN_DISPLAY_NAME }, null, null, null)) {
            if (cursor == null) throw new IllegalStateException();
            while (cursor.moveToNext()) {
                if (++count > 1000) throw new IllegalStateException();
                if (name.equals(cursor.getString(1))) {
                    if (result != null) throw new IllegalStateException();
                    result = DocumentsContract.buildDocumentUriUsingTree(parent, cursor.getString(0));
                }
            }
        }
        return result;
    }

    private static byte[] bridgeBytes(String nonce, String role) {
        byte[] expected = synthetic(1048576);
        byte[] header = ("Personal Hub synthetic FolderSync probe " + nonce + " " + role + "\n")
            .getBytes(StandardCharsets.UTF_8);
        System.arraycopy(header, 0, expected, 0, header.length);
        return expected;
    }

    private static void bridge(Context context, UriPermission grant, String action, String nonce, JSONObject result) throws Exception {
        if (!nonce.matches("[a-f0-9]{32}") || !grant.isReadPermission() || !grant.isWritePermission()) {
            throw new IllegalArgumentException();
        }
        Uri root = DocumentsContract.buildDocumentUriUsingTree(grant.getUri(), DocumentsContract.getTreeDocumentId(grant.getUri()));
        Uri folder = findChild(context, root, ".personal-hub-sync");
        if (folder == null) throw new FileNotFoundException();
        String phoneName = "probe-" + nonce + "-phone.bin";
        String pcName = "probe-" + nonce + "-pc.bin";
        stage = "bridge_" + action;
        Uri phone = findChild(context, folder, phoneName);
        if ("create".equals(action) && phone == null) {
            phone = DocumentsContract.createDocument(context.getContentResolver(), folder, "application/octet-stream", phoneName);
            if (phone == null || !phoneName.equals(metadata(context, phone).getString("name"))) {
                throw new IllegalStateException();
            }
            try (OutputStream stream = context.getContentResolver().openOutputStream(phone, "w")) {
                if (stream == null) throw new IllegalStateException();
                stream.write(bridgeBytes(nonce, "phone"));
                stream.flush();
            }
        }
        Uri pc = findChild(context, folder, pcName);
        boolean phoneMatches = phone != null && matchesBytes(context, phone, bridgeBytes(nonce, "phone"));
        boolean pcMatches = pc != null && matchesBytes(context, pc, bridgeBytes(nonce, "pc"));
        if ("cleanup".equals(action)) {
            if (phone != null) {
                if (!phoneMatches) throw new IllegalStateException();
                if (!DocumentsContract.deleteDocument(context.getContentResolver(), phone)) throw new IllegalStateException();
            }
            if (pc != null) {
                if (!pcMatches) throw new IllegalStateException();
                if (!DocumentsContract.deleteDocument(context.getContentResolver(), pc)) throw new IllegalStateException();
            }
            result.put("bridge_cleanup_verified", findChild(context, folder, phoneName) == null
                && findChild(context, folder, pcName) == null);
        } else if (!"check".equals(action) && !"create".equals(action)) {
            throw new IllegalArgumentException();
        }
        result.put("bridge_phone_present", phone != null);
        result.put("bridge_phone_matches", phoneMatches);
        result.put("bridge_pc_present", pc != null);
        result.put("bridge_pc_matches", pcMatches);
        result.put("bridge_completed", true);
    }

    private static void probe(Context context, UriPermission grant, JSONObject result) throws Exception {
        if (!grant.isReadPermission() || !grant.isWritePermission()
                || !DocumentsContract.isTreeUri(grant.getUri())) throw new SecurityException();
        Uri tree = grant.getUri();
        Uri root = DocumentsContract.buildDocumentUriUsingTree(tree, DocumentsContract.getTreeDocumentId(tree));
        stage = "root_capabilities";
        // Root content and filenames are not enumerated or read.
        try (Cursor cursor = context.getContentResolver().query(root,
                new String[] { DocumentsContract.Document.COLUMN_MIME_TYPE,
                    DocumentsContract.Document.COLUMN_FLAGS }, null, null, null)) {
            if (cursor == null || !cursor.moveToFirst()) throw new FileNotFoundException();
            result.put("root_is_directory", DocumentsContract.Document.MIME_TYPE_DIR.equals(cursor.getString(0)));
            result.put("root_supports_create", (cursor.getLong(1) & DocumentsContract.Document.FLAG_DIR_SUPPORTS_CREATE) != 0);
        }
        String name = ".personal-hub-sync-s0-probe-" + UUID.randomUUID().toString();
        Uri scratch = null;
        boolean owned = false;
        try {
            stage = "create_synthetic_directory";
            scratch = DocumentsContract.createDocument(context.getContentResolver(), root,
                    DocumentsContract.Document.MIME_TYPE_DIR, name);
            if (scratch == null || DocumentsContract.getDocumentId(scratch).equals(DocumentsContract.getDocumentId(root))) {
                throw new IllegalStateException();
            }
            JSONObject scratchMetadata = metadata(context, scratch);
            owned = name.equals(scratchMetadata.getString("name"))
                && DocumentsContract.Document.MIME_TYPE_DIR.equals(scratchMetadata.getString("mime"));
            if (!owned) throw new IllegalStateException();
            result.put("scratch_created", true);

            stage = "synthetic_small_roundtrip";
            Uri small = DocumentsContract.createDocument(context.getContentResolver(), scratch,
                    "application/octet-stream", "batch-small.bin");
            if (small == null) throw new IllegalStateException();
            result.put("roundtrip_65536_bytes", roundtrip(context, small, 65536));
            JSONObject first = metadata(context, small);
            result.put("reported_size_matches_small", first.getLong("size") == 65536);
            result.put("file_supports_write", (first.getLong("flags") & DocumentsContract.Document.FLAG_SUPPORTS_WRITE) != 0);
            result.put("file_supports_delete", (first.getLong("flags") & DocumentsContract.Document.FLAG_SUPPORTS_DELETE) != 0);
            boolean renameSupported = (first.getLong("flags") & DocumentsContract.Document.FLAG_SUPPORTS_RENAME) != 0;
            result.put("file_supports_rename", renameSupported);

            stage = "synthetic_large_roundtrip";
            Uri large = DocumentsContract.createDocument(context.getContentResolver(), scratch,
                    "application/octet-stream", "batch-large.bin");
            if (large == null) throw new IllegalStateException();
            result.put("roundtrip_1048576_bytes", roundtrip(context, large, 1048576));
            result.put("reported_size_matches_large", metadata(context, large).getLong("size") == 1048576);

            stage = "synthetic_seek_prefix";
            Uri resumable = DocumentsContract.createDocument(context.getContentResolver(), scratch,
                    "application/octet-stream", "batch-resume.bin");
            if (resumable == null) throw new IllegalStateException();
            byte[] complete = synthetic(1048576);
            try (OutputStream output = context.getContentResolver().openOutputStream(resumable, "w")) {
                if (output == null) throw new IllegalStateException();
                output.write(complete, 0, 1024);
            }
            result.put("seekable_prefix_resume", resumeImmutable(context, resumable, complete));
            byte[] divergent = complete.clone(); divergent[0] ^= 1;
            result.put("divergent_prefix_preserved", !resumeImmutable(context, resumable, divergent)
                    && matchesBytes(context, resumable, complete));

            stage = "synthetic_duplicate_name";
            Uri duplicate = DocumentsContract.createDocument(context.getContentResolver(), scratch,
                    "application/octet-stream", "batch-small.bin");
            if (duplicate == null) throw new IllegalStateException();
            boolean sameId = DocumentsContract.getDocumentId(duplicate).equals(DocumentsContract.getDocumentId(small));
            result.put("duplicate_create_reuses_existing_id", sameId);
            result.put("duplicate_name_policy", sameId ? "existing_id_returned"
                : first.getString("name").equals(metadata(context, duplicate).getString("name"))
                    ? "duplicate_names_allowed" : "new_name_assigned");
            // Only write a fresh independently created object, never the original duplicate target.
            if (!sameId) result.put("duplicate_roundtrip_257_bytes", roundtrip(context, duplicate, 257));
            result.put("duplicate_preserves_original", matches(context, small, 65536));

            stage = "synthetic_rename";
            if (renameSupported) {
                String previous = DocumentsContract.getDocumentId(small);
                Uri renamed = DocumentsContract.renameDocument(context.getContentResolver(), small, "batch-renamed.bin");
                if (renamed == null) throw new IllegalStateException();
                result.put("rename_succeeded", true);
                result.put("rename_changes_document_id", !previous.equals(DocumentsContract.getDocumentId(renamed)));
                result.put("rename_preserves_original_bytes", matches(context, renamed, 65536));
            }

            stage = "synthetic_directory_listing";
            Uri children = DocumentsContract.buildChildDocumentsUriUsingTree(scratch, DocumentsContract.getDocumentId(scratch));
            int listed = 0;
            try (Cursor cursor = context.getContentResolver().query(children,
                    new String[] { DocumentsContract.Document.COLUMN_DOCUMENT_ID }, null, null, null)) {
                if (cursor == null) throw new IllegalStateException();
                while (cursor.moveToNext()) {
                    if (++listed > 16) throw new IllegalStateException();
                }
            }
            result.put("scratch_listing_count", listed);

            stage = "synthetic_delete";
            boolean removed = DocumentsContract.deleteDocument(context.getContentResolver(), large);
            result.put("synthetic_file_delete_succeeded", removed);
            try (InputStream input = context.getContentResolver().openInputStream(large)) {
                result.put("deleted_file_unreadable", false);
            } catch (FileNotFoundException | IllegalArgumentException expected) {
                result.put("deleted_file_unreadable", true);
                result.put("deleted_file_error_type", expected.getClass().getSimpleName());
            }
            result.put("provider_probe_completed", true);
        } finally {
            if (owned && scratch != null) {
                // Delete only this invocation's verified, uniquely named scratch directory.
                result.put("scratch_cleanup_succeeded", DocumentsContract.deleteDocument(context.getContentResolver(), scratch));
                try {
                    metadata(context, scratch);
                    result.put("scratch_cleanup_verified", false);
                } catch (FileNotFoundException | IllegalArgumentException expected) {
                    result.put("scratch_cleanup_verified", true);
                }
            }
        }
    }

    public static String report(Context suppliedContext, String[] args) {
        JSONObject result = new JSONObject();
        try {
            Context context = suppliedContext == null ? targetContext() : suppliedContext;
            result.put("context_package", context.getPackageName());
            result.put("operation_package", context.getOpPackageName());
            result.put("context_uid", context.getApplicationInfo().uid);
            stage = "persisted_grants";
            List<UriPermission> grants = context.getContentResolver().getPersistedUriPermissions();
            JSONArray output = new JSONArray();
            for (int index = 0; index < grants.size(); index++) {
                UriPermission permission = grants.get(index);
                Uri uri = permission.getUri();
                JSONObject item = new JSONObject();
                item.put("index", index);
                item.put("authority", uri.getAuthority());
                item.put("read_grant", permission.isReadPermission());
                item.put("write_grant", permission.isWritePermission());
                item.put("document_tree", DocumentsContract.isTreeUri(uri));
                ProviderInfo provider = context.getPackageManager().resolveContentProvider(uri.getAuthority(), 0);
                item.put("provider_package", provider == null ? JSONObject.NULL : provider.packageName);
                // No queries, filenames, private URI paths, credentials or history are read here.
                output.put(item);
            }
            result.put("status", "ok");
            result.put("grants", output);
            if (args.length == 2 && "probe".equals(args[0])) {
                int selected = Integer.parseInt(args[1]);
                if (selected < 0 || selected >= grants.size()) throw new IllegalArgumentException();
                probe(context, grants.get(selected), result);
            }
            if (args.length == 4 && "bridge".equals(args[0])) {
                int selected = Integer.parseInt(args[1]);
                if (selected < 0 || selected >= grants.size()) throw new IllegalArgumentException();
                bridge(context, grants.get(selected), args[2], args[3], result);
            }
        } catch (Throwable failure) {
            try {
                result.put("status", "failed");
                result.put("error_type", failure.getClass().getSimpleName());
                result.put("stage", stage);
                JSONArray causes = new JSONArray();
                Throwable cause = failure.getCause();
                for (int index = 0; cause != null && index < 8; index++) {
                    causes.put(cause.getClass().getSimpleName());
                    cause = cause.getCause();
                }
                result.put("cause_types", causes);
            } catch (Exception ignored) { }
        }
        return result.toString();
    }

    public static void main(String[] args) {
        System.out.println("HUB_S0_JSON=" + report(null, args));
        System.exit(0);
    }
}
