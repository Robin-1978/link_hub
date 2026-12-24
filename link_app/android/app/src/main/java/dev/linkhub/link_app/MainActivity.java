package dev.linkhub.link_app;

import android.content.Intent;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;

import androidx.core.content.FileProvider;
import java.io.File;
import java.util.Arrays;
import java.util.HashMap;
import java.util.Map;
import io.flutter.embedding.android.FlutterActivity;
import io.flutter.embedding.engine.FlutterEngine;
import io.flutter.plugin.common.MethodChannel;

public class MainActivity extends FlutterActivity {
    private static final String CHANNEL = "dev.linkhub.link_app/updates";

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
    }
}
