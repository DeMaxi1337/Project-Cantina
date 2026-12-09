package com.aghartastudio.googleplay.shufflepuck;

import android.app.Activity;
import android.app.AppComponentFactory;
import android.app.Application;
import android.os.Build;
import android.os.Bundle;
import android.view.View;
import android.view.ViewGroup;
import android.view.Window;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;

public final class WidescreenComponentFactory extends AppComponentFactory {
    private static void restoreSaveIfCorrupt(Activity activity) {
        try {
            File filesDir = activity.getFilesDir();
            File primary = new File(filesDir, "data.dat");
            File backup = new File(filesDir, "data.dat.bak");
            if ((!primary.exists() || primary.length() == 0) && backup.exists() && backup.length() > 0) {
                copyAtomic(backup, primary);
            }
        } catch (Throwable ignored) {
        }
    }

    private static void backupSave(Activity activity) {
        try {
            File filesDir = activity.getFilesDir();
            File primary = new File(filesDir, "data.dat");
            File backup = new File(filesDir, "data.dat.bak");
            if (primary.exists() && primary.length() > 0) {
                copyAtomic(primary, backup);
            }
        } catch (Throwable ignored) {
        }
    }

    private static void copyAtomic(File src, File dst) throws Exception {
        File tmp = new File(dst.getParentFile(), dst.getName() + ".tmp");
        try (FileInputStream in = new FileInputStream(src);
             FileOutputStream out = new FileOutputStream(tmp)) {
            byte[] buf = new byte[8192];
            int n;
            while ((n = in.read(buf)) > 0) {
                out.write(buf, 0, n);
            }
            out.getFD().sync();
        }
        if (dst.exists()) {
            dst.delete();
        }
        tmp.renameTo(dst);
    }
    private static void applyWidescreen(Activity activity) {
        Window window = activity.getWindow();
        if (window == null) {
            return;
        }
        if (Build.VERSION.SDK_INT >= 28) {
            WindowManager.LayoutParams lp = window.getAttributes();
            lp.layoutInDisplayCutoutMode = Build.VERSION.SDK_INT >= 30
                    ? WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS
                    : WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
            window.setAttributes(lp);
        }
        View decor = window.peekDecorView();
        if (decor == null) {
            return;
        }
        if (Build.VERSION.SDK_INT >= 30) {
            window.setDecorFitsSystemWindows(false);
            WindowInsetsController ctrl = window.getInsetsController();
            if (ctrl != null) {
                ctrl.hide(WindowInsets.Type.statusBars() | WindowInsets.Type.navigationBars());
                ctrl.setSystemBarsBehavior(
                        WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
            }
            decor.setOnApplyWindowInsetsListener((v, insets) -> WindowInsets.CONSUMED);
        }
        decor.setPadding(0, 0, 0, 0);
        View content = activity.findViewById(android.R.id.content);
        if (content != null) {
            content.setPadding(0, 0, 0, 0);
            if (content instanceof ViewGroup) {
                ViewGroup vg = (ViewGroup) content;
                for (int i = 0; i < vg.getChildCount(); i++) {
                    vg.getChildAt(i).setPadding(0, 0, 0, 0);
                }
            }
        }
        decor.setSystemUiVisibility(
                View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                        | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                        | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                        | View.SYSTEM_UI_FLAG_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY);
        decor.requestApplyInsets();
    }

    @Override
    public Application instantiateApplication(ClassLoader cl, String className)
            throws InstantiationException, IllegalAccessException, ClassNotFoundException {
        Application app = super.instantiateApplication(cl, className);
        app.registerActivityLifecycleCallbacks(new Application.ActivityLifecycleCallbacks() {
            @Override
            public void onActivityCreated(Activity activity, Bundle savedInstanceState) {
                restoreSaveIfCorrupt(activity);
                applyWidescreen(activity);
                KeepAliveService.start(activity);
            }

            @Override
            public void onActivityStarted(Activity activity) {
                applyWidescreen(activity);
            }

            @Override
            public void onActivityResumed(Activity activity) {
                applyWidescreen(activity);
            }

            @Override
            public void onActivityPaused(Activity activity) {
                backupSave(activity);
            }

            @Override
            public void onActivityStopped(Activity activity) {
                backupSave(activity);
            }

            @Override
            public void onActivitySaveInstanceState(Activity activity, Bundle outState) {}

            @Override
            public void onActivityDestroyed(Activity activity) {
                backupSave(activity);
                if (activity.isFinishing()) {
                    KeepAliveService.stop(activity);
                }
            }
        });
        return app;
    }
}
