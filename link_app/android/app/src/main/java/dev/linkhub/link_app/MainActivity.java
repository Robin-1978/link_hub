package dev.linkhub.link_app;

import android.content.Intent;
import android.Manifest;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.provider.MediaStore;
import android.provider.Settings;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;
import android.speech.RecognitionListener;
import android.speech.RecognizerIntent;
import android.speech.SpeechRecognizer;

import androidx.core.content.FileProvider;
import java.io.File;
import java.io.FileInputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.security.MessageDigest;
import java.util.Arrays;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.HashMap;
import java.util.Map;
import io.flutter.embedding.android.FlutterActivity;
import io.flutter.embedding.engine.FlutterEngine;
import io.flutter.plugin.common.EventChannel;
import io.flutter.plugin.common.MethodChannel;

public class MainActivity extends FlutterActivity {
    private static final String CHANNEL = "dev.linkhub.link_app/updates";
    private static final String TTS_CHANNEL = "dev.linkhub.link_app/tts";
    private static final String TTS_EVENTS = "dev.linkhub.link_app/tts_events";
    private static final String ASR_CHANNEL = "dev.linkhub.link_app/asr";
    private static final String ASR_EVENTS = "dev.linkhub.link_app/asr_events";
    private TextToSpeech textToSpeech;
    private boolean ttsReady = false;
    private String pendingTtsText;
    private String pendingTtsId;
    private String activeTtsId;
    private int pendingUtterances;
    private EventChannel.EventSink ttsEvents;
    private SpeechRecognizer speechRecognizer;
    private EventChannel.EventSink asrEvents;
    private boolean asrListening = false;
    private boolean asrOnDevice = false;

    private void emitAsr(String state, String text, String error) {
        if (asrEvents == null) return;
        Map<String, Object> event = new HashMap<>();
        event.put("state", state);
        if (text != null && !text.isEmpty()) event.put("text", text);
        if (error != null && !error.isEmpty()) event.put("error", error);
        runOnUiThread(() -> {
            if (asrEvents != null) asrEvents.success(event);
        });
    }

    private String asrError(int code) {
        switch (code) {
            case SpeechRecognizer.ERROR_AUDIO:
                return "麦克风不可用";
            case SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS:
                return "需要麦克风权限";
            case SpeechRecognizer.ERROR_NETWORK:
            case SpeechRecognizer.ERROR_NETWORK_TIMEOUT:
                return asrOnDevice
                    ? "本地语音模型不可用"
                    : "系统语音识别网络不可用，请检查网络或系统语音服务";
            case SpeechRecognizer.ERROR_NO_MATCH:
                return "没有识别到语音";
            case SpeechRecognizer.ERROR_RECOGNIZER_BUSY:
                return "语音识别正在使用";
            case SpeechRecognizer.ERROR_SPEECH_TIMEOUT:
                return "没有检测到说话";
            case SpeechRecognizer.ERROR_LANGUAGE_UNAVAILABLE:
                return "中文语音模型未下载，请在系统语音设置中下载语言包";
            case SpeechRecognizer.ERROR_LANGUAGE_NOT_SUPPORTED:
                return "系统语音服务不支持当前语言";
            default:
                return "系统语音识别失败";
        }
    }

    private void initializeAsr() {
        if (speechRecognizer != null) return;
        if (!SpeechRecognizer.isRecognitionAvailable(this)) {
            throw new IllegalStateException("系统没有可用的语音识别服务");
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S &&
            SpeechRecognizer.isOnDeviceRecognitionAvailable(this)) {
            try {
                speechRecognizer = SpeechRecognizer.createOnDeviceSpeechRecognizer(this);
                asrOnDevice = true;
            } catch (UnsupportedOperationException ignored) {
                speechRecognizer = SpeechRecognizer.createSpeechRecognizer(this);
                asrOnDevice = false;
            }
        } else {
            speechRecognizer = SpeechRecognizer.createSpeechRecognizer(this);
            asrOnDevice = false;
        }
        speechRecognizer.setRecognitionListener(new RecognitionListener() {
            private String bestText(Bundle results) {
                ArrayList<String> values = results == null
                    ? null
                    : results.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION);
                return values == null || values.isEmpty() ? "" : values.get(0);
            }

            @Override public void onReadyForSpeech(Bundle params) {
                emitAsr("ready", null, null);
            }

            @Override public void onBeginningOfSpeech() {
                emitAsr("started", null, null);
            }

            @Override public void onRmsChanged(float rmsdB) {}
            @Override public void onBufferReceived(byte[] buffer) {}

            @Override public void onEndOfSpeech() {
                emitAsr("processing", null, null);
            }

            @Override public void onError(int error) {
                asrListening = false;
                emitAsr("error", null, asrError(error));
            }

            @Override public void onResults(Bundle results) {
                asrListening = false;
                emitAsr("result", bestText(results), null);
            }

            @Override public void onPartialResults(Bundle results) {
                String text = bestText(results);
                if (!text.isEmpty()) emitAsr("partial", text, null);
            }

            @Override public void onEvent(int eventType, Bundle params) {}
        });
    }

    private void startAsr(String language) {
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO)
            != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[] {Manifest.permission.RECORD_AUDIO}, 4201);
            throw new SecurityException("permission");
        }
        initializeAsr();
        if (asrListening) speechRecognizer.cancel();
        Intent intent = new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
            .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL,
                RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            .putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
            .putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
            .putExtra(RecognizerIntent.EXTRA_PREFER_OFFLINE, asrOnDevice);
        if (language != null && !language.isEmpty()) {
            intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE, language);
        }
        asrListening = true;
        speechRecognizer.startListening(intent);
        emitAsr("listening", null, null);
    }

    private void stopAsr() {
        if (speechRecognizer == null || !asrListening) return;
        speechRecognizer.stopListening();
    }

    private void cancelAsr() {
        if (speechRecognizer != null) speechRecognizer.cancel();
        asrListening = false;
        emitAsr("cancelled", null, null);
    }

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

    private void emitTts(String state, String id, String error) {
        if (ttsEvents == null) return;
        Map<String, Object> event = new HashMap<>();
        event.put("state", state);
        if (id != null) event.put("id", id);
        if (error != null) event.put("error", error);
        runOnUiThread(() -> {
            if (ttsEvents != null) ttsEvents.success(event);
        });
    }

    private void initializeTts() {
        if (textToSpeech != null) return;
        textToSpeech = new TextToSpeech(this, status -> {
            if (status != TextToSpeech.SUCCESS) {
                ttsReady = false;
                emitTts("error", pendingTtsId, "TTS engine initialization failed");
                pendingTtsText = null;
                pendingTtsId = null;
                return;
            }
            ttsReady = true;
            textToSpeech.setOnUtteranceProgressListener(new UtteranceProgressListener() {
                @Override
                public void onStart(String utteranceId) {
                    emitTts("started", activeTtsId, null);
                }

                @Override
                public void onDone(String utteranceId) {
                    if (activeTtsId == null || !utteranceId.startsWith(activeTtsId + ":")) {
                        return;
                    }
                    pendingUtterances--;
                    if (pendingUtterances <= 0) {
                        String id = activeTtsId;
                        activeTtsId = null;
                        emitTts("done", id, null);
                    }
                }

                @Override
                public void onError(String utteranceId) {
                    if (activeTtsId == null || !utteranceId.startsWith(activeTtsId + ":")) {
                        return;
                    }
                    String id = activeTtsId;
                    activeTtsId = null;
                    emitTts("error", id, "TTS synthesis failed");
                }
            });
            if (pendingTtsText != null && pendingTtsId != null) {
                String text = pendingTtsText;
                String id = pendingTtsId;
                pendingTtsText = null;
                pendingTtsId = null;
                speakTtsNow(text, id);
            }
        });
    }

    private List<String> splitTtsText(String text) {
        int max = Math.max(800, Math.min(TextToSpeech.getMaxSpeechInputLength() - 100, 3500));
        List<String> parts = new ArrayList<>();
        String remaining = text.trim();
        while (remaining.length() > max) {
            int cut = -1;
            for (int i = max; i > max / 2; i--) {
                char c = remaining.charAt(i - 1);
                if (c == '\n' || c == '。' || c == '！' || c == '？' || c == '.' || c == '!' || c == '?') {
                    cut = i;
                    break;
                }
            }
            if (cut < 1) cut = max;
            parts.add(remaining.substring(0, cut).trim());
            remaining = remaining.substring(cut).trim();
        }
        if (!remaining.isEmpty()) parts.add(remaining);
        return parts;
    }

    private void speakTtsNow(String text, String id) {
        if (!ttsReady || textToSpeech == null) return;
        List<String> parts = splitTtsText(text);
        if (parts.isEmpty()) return;
        textToSpeech.stop();
        Locale locale = text.matches(".*[\\u4e00-\\u9fff].*")
            ? Locale.SIMPLIFIED_CHINESE : Locale.US;
        int language = textToSpeech.setLanguage(locale);
        if (language == TextToSpeech.LANG_MISSING_DATA ||
            language == TextToSpeech.LANG_NOT_SUPPORTED) {
            emitTts("error", id, "所选语言没有可用语音数据");
            return;
        }
        activeTtsId = id;
        pendingUtterances = parts.size();
        for (int i = 0; i < parts.size(); i++) {
            int result = textToSpeech.speak(
                parts.get(i),
                i == 0 ? TextToSpeech.QUEUE_FLUSH : TextToSpeech.QUEUE_ADD,
                new Bundle(),
                id + ":" + i);
            if (result == TextToSpeech.ERROR) {
                activeTtsId = null;
                pendingUtterances = 0;
                emitTts("error", id, "TTS synthesis failed");
                return;
            }
        }
        emitTts("queued", id, null);
    }

    private void speakTts(String text, String id) {
        if (text == null || text.trim().isEmpty() || id == null || id.isEmpty()) return;
        if (!ttsReady) {
            pendingTtsText = text;
            pendingTtsId = id;
            initializeTts();
            return;
        }
        speakTtsNow(text, id);
    }

    private void stopTts() {
        pendingTtsText = null;
        pendingTtsId = null;
        String id = activeTtsId;
        activeTtsId = null;
        if (textToSpeech != null) textToSpeech.stop();
        emitTts("stopped", id, null);
    }

    @Override
    public void configureFlutterEngine(FlutterEngine engine) {
        super.configureFlutterEngine(engine);
        new MethodChannel(engine.getDartExecutor().getBinaryMessenger(), "dev.linkhub.link_app/alerts")
            .setMethodCallHandler((call, result) -> {
                boolean en = Boolean.TRUE.equals(call.argument("en"));
                switch (call.method) {
                    case "resume":
                        result.success(LinkMessages.enabled(this) && LinkMessages.enable(this, true, en));
                        break;
                    case "take":
                        result.success(LinkMessages.take(this));
                        break;
                    case "enable":
                        boolean on = Boolean.TRUE.equals(call.argument("on"));
                        if (on && Build.VERSION.SDK_INT >= 33 &&
                            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
                            if (permissionResult != null) { result.success(false); return; }
                            permissionResult = result;
                            permissionEnglish = en;
                            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 8401);
                        } else {
                            result.success(LinkMessages.enable(this, on, en));
                        }
                        break;
                    case "post":
                        LinkMessages.post(this, call.argument("key"), call.argument("title"), call.argument("target"));
                        result.success(null);
                        break;
                    default: result.notImplemented();
                }
            });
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
        new EventChannel(engine.getDartExecutor().getBinaryMessenger(), TTS_EVENTS)
            .setStreamHandler(new EventChannel.StreamHandler() {
                @Override
                public void onListen(Object arguments, EventChannel.EventSink events) {
                    ttsEvents = events;
                }

                @Override
                public void onCancel(Object arguments) {
                    ttsEvents = null;
                }
            });
        new MethodChannel(engine.getDartExecutor().getBinaryMessenger(), TTS_CHANNEL)
            .setMethodCallHandler((call, result) -> {
                try {
                    switch (call.method) {
                        case "speak":
                            speakTts(call.argument("text"), call.argument("id"));
                            result.success(true);
                            break;
                        case "stop":
                            stopTts();
                            result.success(true);
                            break;
                        case "status":
                            Map<String, Object> status = new HashMap<>();
                            status.put("ready", ttsReady);
                            status.put(
                                "defaultEngine",
                                textToSpeech == null ? null : textToSpeech.getDefaultEngine());
                            result.success(status);
                            break;
                        default:
                            result.notImplemented();
                    }
                } catch (Exception e) {
                    result.error("tts", "TTS unavailable", e.getMessage());
                }
            });
        new EventChannel(engine.getDartExecutor().getBinaryMessenger(), ASR_EVENTS)
            .setStreamHandler(new EventChannel.StreamHandler() {
                @Override
                public void onListen(Object arguments, EventChannel.EventSink events) {
                    asrEvents = events;
                }

                @Override
                public void onCancel(Object arguments) {
                    asrEvents = null;
                }
            });
        new MethodChannel(engine.getDartExecutor().getBinaryMessenger(), ASR_CHANNEL)
            .setMethodCallHandler((call, result) -> {
                try {
                    switch (call.method) {
                        case "start":
                            startAsr(call.argument("language"));
                            result.success(true);
                            break;
                        case "stop":
                            stopAsr();
                            result.success(true);
                            break;
                        case "cancel":
                            cancelAsr();
                            result.success(true);
                            break;
                        case "status":
                            Map<String, Object> status = new HashMap<>();
                            status.put("available", SpeechRecognizer.isRecognitionAvailable(this));
                            status.put("permission", checkSelfPermission(
                                Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED);
                            status.put("listening", asrListening);
                            status.put("onDeviceActive", asrOnDevice);
                            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                                status.put("onDevice",
                                    SpeechRecognizer.isOnDeviceRecognitionAvailable(this));
                            } else {
                                status.put("onDevice", false);
                            }
                            result.success(status);
                            break;
                        default:
                            result.notImplemented();
                    }
                } catch (SecurityException e) {
                    result.error("permission", "需要麦克风权限", null);
                } catch (Exception e) {
                    result.error("asr", "系统语音识别不可用", e.getMessage());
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

    private MethodChannel.Result permissionResult;
    private boolean permissionEnglish;

    @Override public void onRequestPermissionsResult(int request, String[] permissions, int[] grants) {
        super.onRequestPermissionsResult(request, permissions, grants);
        if (request == 8401 && permissionResult != null) {
            permissionResult.success(LinkMessages.enable(this, true, permissionEnglish));
            permissionResult = null;
        }
    }

    @Override protected void onNewIntent(Intent intent) {
        setIntent(intent);
        super.onNewIntent(intent);
    }

    @Override
    protected void onDestroy() {
        if (isFinishing()) stopService(new Intent(this, LinkMessages.class));
        stopTts();
        if (textToSpeech != null) {
            textToSpeech.shutdown();
            textToSpeech = null;
        }
        cancelAsr();
        if (speechRecognizer != null) {
            speechRecognizer.destroy();
            speechRecognizer = null;
        }
        super.onDestroy();
    }
}
