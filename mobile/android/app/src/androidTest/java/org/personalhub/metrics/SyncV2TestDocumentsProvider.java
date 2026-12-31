package org.personalhub.metrics;

import android.content.Intent;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.os.Build;
import android.os.Bundle;
import android.os.CancellationSignal;
import android.os.ParcelFileDescriptor;
import android.provider.DocumentsContract;
import android.provider.DocumentsProvider;
import java.io.File;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.util.Arrays;
import java.util.Comparator;

/** Emulator-only test APK component; framework/Java only for its separate process. */
public final class SyncV2TestDocumentsProvider extends DocumentsProvider {
    private long queries;
    private boolean dropWrites;
    private void checkEmulator() {
        if (!"ranchu".equals(Build.HARDWARE) && !"goldfish".equals(Build.HARDWARE)) throw new SecurityException();
    }
    private File root() {
        checkEmulator();
        File value = new File(getContext().getFilesDir(), "synthetic-sync-provider-fixture");
        value.mkdirs();
        return value;
    }
    private File file(String id) throws FileNotFoundException {
        checkEmulator();
        if (!id.equals("root")) {
            if (!id.startsWith("root/")) throw new SecurityException();
            for (String part : id.substring(5).split("/", -1))
                if (!part.matches("[a-z0-9.-]{1,255}") || part.equals(".") || part.equals("..")) throw new SecurityException();
        }
        try {
            File base = root().getCanonicalFile();
            File value = id.equals("root") ? base : new File(base, id.substring(5)).getCanonicalFile();
            if (!value.equals(base) && !value.getPath().startsWith(base.getPath() + File.separator)) throw new SecurityException();
            return value;
        } catch (IOException error) { throw new FileNotFoundException(); }
    }
    @Override public boolean onCreate() { return "ranchu".equals(Build.HARDWARE) || "goldfish".equals(Build.HARDWARE); }
    @Override public Cursor queryRoots(String[] projection) {
        checkEmulator(); queries++;
        String[] columns = projection != null ? projection : new String[] {"root_id", "document_id", "title", "flags"};
        MatrixCursor cursor = new MatrixCursor(columns);
        Object[] row = new Object[columns.length];
        for (int n = 0; n < columns.length; n++) {
            switch (columns[n]) {
                case "root_id": row[n] = "synthetic"; break;
                case "document_id": row[n] = "root"; break;
                case "title": row[n] = "Synthetic sync provider"; break;
                case "flags": row[n] = DocumentsContract.Root.FLAG_SUPPORTS_CREATE; break;
            }
        }
        cursor.addRow(row); return cursor;
    }
    private String[] columns(String[] projection) {
        return projection != null ? projection : new String[] {"document_id", "_display_name", "mime_type", "flags", "_size"};
    }
    private void add(MatrixCursor cursor, String id) throws FileNotFoundException {
        File value = file(id);
        if (!value.exists()) throw new FileNotFoundException();
        String[] columns = cursor.getColumnNames();
        Object[] row = new Object[columns.length];
        for (int n = 0; n < columns.length; n++) {
            switch (columns[n]) {
                case "document_id": row[n] = id; break;
                case "_display_name": row[n] = value.getName(); break;
                case "mime_type": row[n] = value.isDirectory() ? DocumentsContract.Document.MIME_TYPE_DIR : "application/octet-stream"; break;
                case "flags": row[n] = DocumentsContract.Document.FLAG_SUPPORTS_DELETE | (value.isDirectory() ? DocumentsContract.Document.FLAG_DIR_SUPPORTS_CREATE : DocumentsContract.Document.FLAG_SUPPORTS_WRITE); break;
                case "_size": row[n] = value.length(); break;
                case "last_modified": row[n] = value.lastModified(); break;
            }
        }
        cursor.addRow(row);
    }
    @Override public Cursor queryDocument(String id, String[] projection) throws FileNotFoundException {
        checkEmulator(); queries++;
        MatrixCursor cursor = new MatrixCursor(columns(projection)); add(cursor, id); return cursor;
    }
    @Override public Cursor queryChildDocuments(String parent, String[] projection, String order) throws FileNotFoundException {
        checkEmulator(); queries++;
        MatrixCursor cursor = new MatrixCursor(columns(projection));
        File[] children = file(parent).listFiles();
        if (children != null) {
            Arrays.sort(children, Comparator.comparing(File::getName));
            for (File child : children) add(cursor, parent + "/" + child.getName());
        }
        return cursor;
    }
    @Override public String createDocument(String parent, String mime, String name) throws FileNotFoundException {
        checkEmulator();
        if (!name.matches("[a-z0-9.-]{1,255}") || name.equals(".") || name.equals("..")) throw new SecurityException();
        String id = parent + "/" + name;
        int suffix = 1;
        while (file(id).exists()) id = parent + "/" + name + "-" + (++suffix);
        try {
            if (!(DocumentsContract.Document.MIME_TYPE_DIR.equals(mime) ? file(id).mkdir() : file(id).createNewFile())) throw new FileNotFoundException();
        } catch (IOException error) { throw new FileNotFoundException(); }
        return id;
    }
    @Override public ParcelFileDescriptor openDocument(String id, String mode, CancellationSignal signal) throws FileNotFoundException {
        checkEmulator(); queries++;
        if (dropWrites && mode.contains("w")) return ParcelFileDescriptor.open(new File("/dev/null"), ParcelFileDescriptor.MODE_WRITE_ONLY);
        return ParcelFileDescriptor.open(file(id), ParcelFileDescriptor.parseMode(mode));
    }
    private void delete(File value) throws FileNotFoundException {
        File[] children = value.listFiles();
        if (children != null) for (File child : children) delete(child);
        if (!value.delete()) throw new FileNotFoundException();
    }
    @Override public void deleteDocument(String id) throws FileNotFoundException {
        checkEmulator(); if (id.equals("root")) throw new SecurityException(); delete(file(id));
    }
    @Override public boolean isChildDocument(String parent, String id) {
        try { return file(id).getPath().startsWith(file(parent).getPath() + File.separator); }
        catch (FileNotFoundException error) { return false; }
    }
    @Override public Bundle call(String method, String arg, Bundle extras) {
        checkEmulator();
        if (method.equals("sync-test-reset")) {
            try { delete(root()); } catch (FileNotFoundException error) { throw new IllegalStateException(error); }
            root(); queries = 0; dropWrites = false;
            getContext().grantUriPermission("org.personalhub.metrics", DocumentsContract.buildTreeDocumentUri("org.personalhub.metrics.test.sync.documents", "root"),
                Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION | Intent.FLAG_GRANT_PREFIX_URI_PERMISSION);
            return new Bundle();
        }
        if (method.equals("sync-test-stats")) { Bundle result = new Bundle(); result.putLong("queries", queries); return result; }
        if (method.equals("sync-test-drop-writes")) { dropWrites = "yes".equals(arg); return new Bundle(); }
        return super.call(method, arg, extras);
    }
}
