package app.ytext;

import android.Manifest;
import android.content.ActivityNotFoundException;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Intent;
import android.media.MediaScannerConnection;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.provider.MediaStore;
import android.util.Base64;
import androidx.core.content.FileProvider;
import com.getcapacitor.JSObject;
import com.getcapacitor.PermissionState;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import com.getcapacitor.annotation.Permission;
import com.getcapacitor.annotation.PermissionCallback;
import java.io.BufferedOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.OutputStream;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;

/**
 * Saves a file (the PDF) into the phone's Downloads folder, in a "YText" folder, and can open it.
 * Android 10 and newer: MediaStore, no permission needed. Android 8-9: the storage permission, asked once.
 */
@CapacitorPlugin(
    name = "Downloads",
    permissions = { @Permission(strings = { Manifest.permission.WRITE_EXTERNAL_STORAGE }, alias = "storage") }
)
public class DownloadsPlugin extends Plugin {
    private static final String FOLDER = "YText";
    private final ConcurrentHashMap<String, PendingSave> pending = new ConcurrentHashMap<>();

    private static final class PendingSave {
        final OutputStream out;
        final Uri uri;
        final File file;
        final String name;
        final String mime;
        boolean closed;

        PendingSave(OutputStream out, Uri uri, File file, String name, String mime) {
            this.out = out;
            this.uri = uri;
            this.file = file;
            this.name = name;
            this.mime = mime;
        }
    }

    @PluginMethod
    public void save(PluginCall call) {
        if (call.getString("filename") == null || call.getString("data") == null) {
            call.reject("filename and data are required");
            return;
        }
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q && getPermissionState("storage") != PermissionState.GRANTED) {
            requestPermissionForAlias("storage", call, "storageGranted");
            return;
        }
        write(call);
    }

    @PermissionCallback
    private void storageGranted(PluginCall call) {
        if (getPermissionState("storage") == PermissionState.GRANTED) {
            write(call);
        } else {
            call.reject("YText needs storage permission to save files to Downloads.", "denied");
        }
    }

    @PluginMethod
    public void begin(PluginCall call) {
        if (call.getString("filename") == null) {
            call.reject("filename is required");
            return;
        }
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q && getPermissionState("storage") != PermissionState.GRANTED) {
            requestPermissionForAlias("storage", call, "beginGranted");
            return;
        }
        startSave(call);
    }

    @PermissionCallback
    private void beginGranted(PluginCall call) {
        if (getPermissionState("storage") == PermissionState.GRANTED) {
            startSave(call);
        } else {
            call.reject("YText needs storage permission to save files to Downloads.", "denied");
        }
    }

    private PendingSave openSave(String rawName, String mime) throws Exception {
        String name = rawName.replaceAll("[\\\\/:*?\"<>|]+", "_");
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            ContentResolver resolver = getContext().getContentResolver();
            ContentValues values = new ContentValues();
            values.put(MediaStore.MediaColumns.DISPLAY_NAME, name);
            values.put(MediaStore.MediaColumns.MIME_TYPE, mime);
            values.put(MediaStore.MediaColumns.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/" + FOLDER);
            values.put(MediaStore.MediaColumns.IS_PENDING, 1);
            Uri uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values);
            if (uri == null) throw new Exception("Android didn't create the file.");
            OutputStream raw = resolver.openOutputStream(uri);
            if (raw == null) {
                resolver.delete(uri, null, null);
                throw new Exception("Android didn't open the file.");
            }
            return new PendingSave(new BufferedOutputStream(raw, 65536), uri, null, name, mime);
        }
        File dir = new File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS), FOLDER);
        if (!dir.exists() && !dir.mkdirs()) throw new Exception("Couldn't create the Downloads/YText folder.");
        File file = unique(dir, name);
        return new PendingSave(new BufferedOutputStream(new FileOutputStream(file), 65536), null, file, file.getName(), mime);
    }

    private JSObject finalizeSave(PendingSave s) throws Exception {
        synchronized (s) {
            if (!s.closed) {
                s.out.flush();
                s.out.close();
                s.closed = true;
            }
        }
        Uri uri = s.uri;
        String shown = s.name;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            ContentResolver resolver = getContext().getContentResolver();
            ContentValues values = new ContentValues();
            values.put(MediaStore.MediaColumns.IS_PENDING, 0);
            resolver.update(uri, values, null, null);
            shown = queryName(resolver, uri, s.name);
        } else {
            MediaScannerConnection.scanFile(getContext(), new String[] { s.file.getAbsolutePath() }, new String[] { s.mime }, null);
            uri = FileProvider.getUriForFile(getContext(), getContext().getPackageName() + ".fileprovider", s.file);
        }
        JSObject ret = new JSObject();
        ret.put("uri", uri.toString());
        ret.put("name", shown);
        ret.put("folder", "Download/" + FOLDER);
        return ret;
    }

    private void cleanupSave(PendingSave s) {
        synchronized (s) {
            if (!s.closed) {
                try { s.out.close(); } catch (Exception ignored) {}
                s.closed = true;
            }
        }
        try {
            if (s.uri != null) getContext().getContentResolver().delete(s.uri, null, null);
            if (s.file != null && s.file.exists()) s.file.delete();
        } catch (Exception ignored) {}
    }

    private void startSave(PluginCall call) {
        try {
            PendingSave s = openSave(call.getString("filename"), call.getString("mime", "application/pdf"));
            String id = UUID.randomUUID().toString();
            pending.put(id, s);
            JSObject ret = new JSObject();
            ret.put("id", id);
            call.resolve(ret);
        } catch (Exception e) {
            call.reject("Couldn't save to Downloads: " + e.getMessage());
        }
    }

    @PluginMethod
    public void chunk(PluginCall call) {
        String id = call.getString("id");
        String data = call.getString("data");
        PendingSave s = id == null ? null : pending.get(id);
        if (s == null || data == null) {
            call.reject("Invalid save session.");
            return;
        }
        byte[] bytes;
        try {
            bytes = Base64.decode(data, Base64.DEFAULT);
        } catch (IllegalArgumentException e) {
            call.reject("The file data is damaged.");
            return;
        }
        try {
            synchronized (s) {
                if (s.closed) throw new Exception("Save already closed.");
                s.out.write(bytes);
            }
            call.resolve();
        } catch (Exception e) {
            pending.remove(id);
            cleanupSave(s);
            call.reject("Couldn't save to Downloads: " + e.getMessage());
        }
    }

    @PluginMethod
    public void finish(PluginCall call) {
        String id = call.getString("id");
        PendingSave s = id == null ? null : pending.remove(id);
        if (s == null) {
            call.reject("Invalid save session.");
            return;
        }
        try {
            call.resolve(finalizeSave(s));
        } catch (Exception e) {
            cleanupSave(s);
            call.reject("Couldn't save to Downloads: " + e.getMessage());
        }
    }

    @PluginMethod
    public void abort(PluginCall call) {
        String id = call.getString("id");
        PendingSave s = id == null ? null : pending.remove(id);
        if (s != null) cleanupSave(s);
        call.resolve();
    }

    @Override
    protected void handleOnDestroy() {
        for (PendingSave s : pending.values()) cleanupSave(s);
        pending.clear();
        super.handleOnDestroy();
    }

    private void write(PluginCall call) {
        String mime = call.getString("mime", "application/pdf");
        byte[] bytes;
        try {
            bytes = Base64.decode(call.getString("data"), Base64.DEFAULT);
        } catch (IllegalArgumentException e) {
            call.reject("The file data is damaged.");
            return;
        }
        PendingSave s = null;
        try {
            s = openSave(call.getString("filename"), mime);
            s.out.write(bytes);
            call.resolve(finalizeSave(s));
        } catch (Exception e) {
            if (s != null) cleanupSave(s);
            call.reject("Couldn't save to Downloads: " + e.getMessage());
        }
    }

    private static String queryName(ContentResolver resolver, Uri uri, String fallback) {
        try (android.database.Cursor c = resolver.query(uri, new String[] { MediaStore.MediaColumns.DISPLAY_NAME }, null, null, null)) {
            if (c != null && c.moveToFirst()) return c.getString(0);
        } catch (Exception ignored) {}
        return fallback;
    }

    private static File unique(File dir, String name) {
        File f = new File(dir, name);
        int dot = name.lastIndexOf('.');
        String stem = dot > 0 ? name.substring(0, dot) : name, ext = dot > 0 ? name.substring(dot) : "";
        for (int i = 1; f.exists(); i++) f = new File(dir, stem + " (" + i + ")" + ext);
        return f;
    }

    /** Opens a saved file in a PDF viewer. */
    @PluginMethod
    public void open(PluginCall call) {
        String u = call.getString("uri");
        if (u == null) {
            call.reject("uri is required");
            return;
        }
        Intent intent = new Intent(Intent.ACTION_VIEW);
        intent.setDataAndType(Uri.parse(u), call.getString("mime", "application/pdf"));
        intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
        try {
            getContext().startActivity(intent);
            call.resolve();
        } catch (ActivityNotFoundException e) {
            call.reject("No app on this phone can open PDF files. The file is in Downloads/" + FOLDER + ".", "no_viewer");
        }
    }
}
