package dev.linkhub.link_app;

import android.Manifest;
import android.app.Activity;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.IBinder;

/** The Flutter engine owns the authenticated message streams. No second connection or cloud token. */
public final class LinkMessages extends Service {
    private static final String CONNECTION = "link.connected";
    private static final String WORK = "link.work";
    private static final String OPEN = "dev.linkhub.link_app.OPEN_WORK";

    private static boolean permitted(Context c) {
        return (Build.VERSION.SDK_INT < 33 ||
            c.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED)
            && c.getSystemService(NotificationManager.class).areNotificationsEnabled();
    }

    static boolean enabled(Context c) {
        return permitted(c) && c.getSharedPreferences(CONNECTION, MODE_PRIVATE).getBoolean("enabled", false);
    }

    static boolean enable(Activity activity, boolean on, boolean english) {
        NotificationManager manager = activity.getSystemService(NotificationManager.class);
        Intent service = new Intent(activity, LinkMessages.class);
        if (on && permitted(activity)) {
            manager.createNotificationChannel(new NotificationChannel(CONNECTION,
                english ? "Message connection" : "消息连接", NotificationManager.IMPORTANCE_LOW));
            manager.createNotificationChannel(new NotificationChannel(WORK,
                english ? "Work and decisions" : "工作结果与确认", NotificationManager.IMPORTANCE_HIGH));
            try {
                activity.startForegroundService(service.putExtra("en", english));
            } catch (IllegalStateException | SecurityException e) {
                on = false;
            }
        } else {
            on = false;
        }
        if (!on) {
            activity.stopService(service);
            manager.cancelAll();
        }
        activity.getSharedPreferences(CONNECTION, MODE_PRIVATE).edit().putBoolean("enabled", on).apply();
        return on;
    }

    private static Notification.Builder message(Context c, String channel, String key, String target) {
        Intent tap = new Intent(c, MainActivity.class).setAction(OPEN)
            .setIdentifier(key).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        if (target != null) tap.putExtra("target", target);
        PendingIntent open = PendingIntent.getActivity(c, 0, tap,
            PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        return new Notification.Builder(c, channel)
            .setSmallIcon(R.drawable.ic_work).setContentTitle("Link")
            .setContentIntent(open).setVisibility(Notification.VISIBILITY_PRIVATE);
    }

    static void post(Context c, String key, String title, String target) {
        if (enabled(c)) {
            c.getSystemService(NotificationManager.class).notify(key, 2,
                message(c, WORK, key, target).setContentText(title).setAutoCancel(true).build());
        }
    }

    static String take(Activity activity) {
        Intent intent = activity.getIntent();
        if (!OPEN.equals(intent.getAction())) return null;
        String value = intent.getStringExtra("target");
        intent.removeExtra("target");
        return value;
    }

    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        String title = intent.getBooleanExtra("en", false)
            ? "Receiving messages from your computers" : "正在接收已绑定电脑的消息";
        startForeground(1, message(this, CONNECTION, CONNECTION, null)
            .setContentText(title).setOnlyAlertOnce(true).setOngoing(true).build());
        return START_NOT_STICKY;
    }

    @Override public IBinder onBind(Intent intent) { return null; }
}
