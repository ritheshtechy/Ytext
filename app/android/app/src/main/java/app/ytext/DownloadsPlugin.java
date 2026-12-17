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
import java.io.File;
import java.io.FileOutputStream;
import java.io.OutputStream;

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

    private void write(PluginCall call) {
        String name = call.getString("filename").replaceAll("[\\\\/:*?\"<>|]+", "_");
        String mime = call.getString("mime", "application/pdf");
        byte[] bytes;
        try {
            bytes = Base64.decode(call.getString("data"), Base64.DEFAULT);
        } catch (IllegalArgumentException e) {
            call.reject("The file data is damaged.");
            return;
        }
        try {
            Uri uri;
            String shown;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                ContentResolver resolver = getContext().getContentResolver();
                ContentValues values = new ContentValues();
                values.put(MediaStore.MediaColumns.DISPLAY_NAME, name);
                values.put(MediaStore.MediaColumns.MIME_TYPE, mime);
                values.put(MediaStore.MediaColumns.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/" + FOLDER);
                values.put(MediaStore.MediaColumns.IS_PENDING, 1);
                uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values);
                if (uri == null) throw new Exception("Android didn't create the file.");
                try (OutputStream out = resolver.openOutputStream(uri)) {
                    if (out == null) throw new Exception("Android didn't open the file.");
                    out.write(bytes);
                }
                values.clear();
                values.put(MediaStore.MediaColumns.IS_PENDING, 0);
                resolver.update(uri, values, null, null);
                shown = queryName(resolver, uri, name); // Android adds " (1)" when the name is taken
            } else {
                File dir = new File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS), FOLDER);
                if (!dir.exists() && !dir.mkdirs()) throw new Exception("Couldn't create the Downloads/YText folder.");
                File file = unique(dir, name);
                try (FileOutputStream out = new FileOutputStream(file)) {
                    out.write(bytes);
                }
                MediaScannerConnection.scanFile(getContext(), new String[] { file.getAbsolutePath() }, new String[] { mime }, null);
                uri = FileProvider.getUriForFile(getContext(), getContext().getPackageName() + ".fileprovider", file);
                shown = file.getName();
            }
            JSObject ret = new JSObject();
            ret.put("uri", uri.toString());
            ret.put("name", shown);
            ret.put("folder", "Download/" + FOLDER);
            call.resolve(ret);
        } catch (Exception e) {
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
