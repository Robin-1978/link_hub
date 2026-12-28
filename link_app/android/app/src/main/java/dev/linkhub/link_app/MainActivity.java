package dev.linkhub.link_app;

import android.content.Intent;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.provider.MediaStore;
import android.provider.Settings;

import androidx.core.content.FileProvider;
import java.io.File;
import java.io.FileInputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.security.MessageDigest;
import java.util.Arrays;
import java.util.HashMap;
import java.util.Map;
import io.flutter.embedding.android.FlutterActivity;
import io.flutter.embedding.engine.FlutterEngine;
import io.flutter.plugin.common.MethodChannel;

public class MainActivity extends FlutterActivity {
    private static final String CHANNEL = "dev.linkhub.link_app/updates";

    private static boolean matchesSha256(ContentResolver resolver, Uri uri, String expected)
        throws Exception {
        if (expected == null || expected.isEmpty()) return true;
        MessageDigest digest = MessageDigest.getInstance("SHA-256");
        try (InputStream in = resolver.openInputStream(uri)) {
            if (in == null) return false;
            byte[] buffer = new byte[64 * 1024];
            int count;
            while ((count = in.read(buffer)) != -1) digest.update(buffer, 0, count);
        }
        StringBuilder actual = new StringBuilder();
        for (byte value : digest.digest()) {
            actual.append(String.format("%02x", value & 0xff));
        }
        return actual.toString().equalsIgnoreCase(expected);
    }

    @Override
    public void configureFlutterEngine(FlutterEngine engine) {
        super.configureFlutterEngine(engine);
        new MethodChannel(engine.getDartExecutor().getBinaryMessenger(), CHANNEL)
            .setMethodCallHandler((call, result) -> {
                try {
                    PackageManager manager = getPackageManager();
                    PackageInfo installed = manager.getPackageInfo(
                        getPackageName(), PackageManager.GET_SIGNING_CERTIFICATES);
                    File apk = new File(getCacheDir(), "link-updates/link.apk");
                    switch (call.method) {
                        case "info":
                            Map<String, Object> info = new HashMap<>();
                            info.put("code", installed.getLongVersionCode());
                            info.put("version", installed.versionName);
                            info.put("abi", Build.SUPPORTED_ABIS[0]);
                            info.put("file", apk.getAbsolutePath());
                            result.success(info);
                            break;
                        case "authorize":
                            if (manager.canRequestPackageInstalls()) {
                                result.success(true);
                            } else {
                                startActivity(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                                    Uri.parse("package:" + getPackageName())));
                                result.success(false);
                            }
                            break;
                        case "install":
                            Number code = call.argument("code");
                            // Parsing and signature verification can be slow on large APKs.
                            new Thread(() -> {
                                PackageInfo next;
                                try {
                                    next = manager.getPackageArchiveInfo(apk.getPath(),
                                        PackageManager.GET_SIGNING_CERTIFICATES);
                                    if (next == null || next.signingInfo == null ||
                                        !getPackageName().equals(next.packageName) ||
                                        next.getLongVersionCode() != code.longValue() ||
                                        next.getLongVersionCode() <= installed.getLongVersionCode() ||
                                        !Arrays.equals(installed.signingInfo.getApkContentsSigners(),
                                            next.signingInfo.getApkContentsSigners())) {
                                        throw new SecurityException("unexpected APK");
                                    }
                                } catch (RuntimeException e) {
                                    runOnUiThread(() -> result.error("verify", "Invalid APK", null));
                                    return;
                                }
                                runOnUiThread(() -> {
                                    try {
                                        Uri uri = FileProvider.getUriForFile(this,
                                            getPackageName() + ".updates", apk);
                                        Intent intent = new Intent(Intent.ACTION_VIEW)
                                            .setDataAndType(uri, "application/vnd.android.package-archive")
                                            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                                        startActivity(intent);
                                        result.success(null);
                                    } catch (RuntimeException e) {
                                        result.error("installer", "Installer unavailable", null);
                                    }
                                });
                            }).start();
                            break;
                        default:
                            result.notImplemented();
                    }
                } catch (Exception e) {
                    result.error("android", "Android update unavailable", null);
                }
            });
        new MethodChannel(engine.getDartExecutor().getBinaryMessenger(), "dev.linkhub.link_app/files")
            .setMethodCallHandler((call, result) -> {
                if (!"exportAttachment".equals(call.method) &&
                    !"openAttachment".equals(call.method)) {
                    result.notImplemented();
                    return;
                }
                try {
                    String source = call.argument("path");
                    String id = call.argument("id");
                    String name = call.argument("name");
                    String mime = call.argument("mime");
                    String sha256 = call.argument("sha256");
                    if (source == null || name == null) {
                        result.error("files", "Attachment path is missing", null);
                        return;
                    }
                    File input = new File(source);
                    if (!input.isFile()) {
                        result.error("files", "Attachment file is missing", null);
                        return;
                    }
                    if ("openAttachment".equals(call.method)) {
                        Uri uri = FileProvider.getUriForFile(this,
                            getPackageName() + ".updates", input);
                        Intent intent = new Intent(Intent.ACTION_VIEW)
                            .setDataAndType(uri, mime == null || mime.isEmpty()
                                ? "application/octet-stream" : mime)
                            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                        startActivity(intent);
                        result.success(true);
                        return;
                    }
                    String safeName = name.replaceAll("[/\\\\]", "_").trim();
                    if (safeName.isEmpty() || ".".equals(safeName) || "..".equals(safeName)) {
                        safeName = "attachment";
                    }
                    ContentValues values = new ContentValues();
                    values.put(MediaStore.Downloads.DISPLAY_NAME, safeName);
                    if (id != null && !id.isEmpty()) {
                        values.put(MediaStore.Downloads.TITLE, "link-" + id);
                    }
                    values.put(MediaStore.Downloads.MIME_TYPE,
                        mime == null || mime.isEmpty() ? "application/octet-stream" : mime);
                    values.put(MediaStore.Downloads.RELATIVE_PATH,
                        Environment.DIRECTORY_DOWNLOADS + "/Link");
                    values.put(MediaStore.Downloads.IS_PENDING, 1);
                    ContentResolver resolver = getContentResolver();
                    String relativePath = Environment.DIRECTORY_DOWNLOADS + "/Link";
                    String[] projection = new String[] {
                        MediaStore.Downloads._ID, MediaStore.Downloads.SIZE
                    };
                    Uri collection = MediaStore.Downloads.EXTERNAL_CONTENT_URI;
                    String selection = MediaStore.Downloads.DISPLAY_NAME + "=? AND " +
                        MediaStore.Downloads.RELATIVE_PATH + "=? AND " +
                        MediaStore.Downloads.SIZE + "=? AND " +
                        MediaStore.Downloads.IS_PENDING + "=0";
                    String[] selectionArgs = new String[] {safeName, relativePath,
                        Long.toString(input.length())};
                    if (id != null && !id.isEmpty()) {
                        String byId = MediaStore.Downloads.TITLE + "=? AND " +
                            MediaStore.Downloads.RELATIVE_PATH + "=? AND " +
                            MediaStore.Downloads.IS_PENDING + "=0";
                        try (android.database.Cursor cursor = resolver.query(
                            collection, projection, byId,
                            new String[] {"link-" + id, relativePath}, null)) {
                            if (cursor != null && cursor.moveToFirst()) {
                                long rowId = cursor.getLong(0);
                                Uri existing = Uri.withAppendedPath(collection,
                                    Long.toString(rowId));
                                if (matchesSha256(resolver, existing, sha256)) {
                                    result.success("下载/Link/" + safeName);
                                    return;
                                }
                            }
                        }
                    }
                    // 0.0.39 did not write the Link id into MediaStore. Reuse
                    // such a file when its visible name and verified size match.
                    try (android.database.Cursor cursor = resolver.query(
                        collection, projection, selection, selectionArgs, null)) {
                        if (cursor != null && cursor.moveToFirst()) {
                            long rowId = cursor.getLong(0);
                            Uri existing = Uri.withAppendedPath(collection,
                                Long.toString(rowId));
                            if (matchesSha256(resolver, existing, sha256)) {
                                result.success("下载/Link/" + safeName);
                                return;
                            }
                        }
                    }
                    Uri uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values);
                    if (uri == null) {
                        result.error("files", "Unable to create download", null);
                        return;
                    }
                    try (FileInputStream in = new FileInputStream(input);
                         OutputStream out = resolver.openOutputStream(uri)) {
                        if (out == null) throw new java.io.IOException("Unable to open download");
                        byte[] buffer = new byte[64 * 1024];
                        int count;
                        while ((count = in.read(buffer)) != -1) out.write(buffer, 0, count);
                        out.flush();
                    } catch (Exception copyError) {
                        resolver.delete(uri, null, null);
                        throw copyError;
                    }
                    ContentValues ready = new ContentValues();
                    ready.put(MediaStore.Downloads.IS_PENDING, 0);
                    resolver.update(uri, ready, null, null);
                    result.success("下载/Link/" + safeName);
                } catch (Exception e) {
                    result.error("files", "无法保存附件", e.getMessage());
                }
            });
    }
}
