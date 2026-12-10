package com.aghartastudio.googleplay.shufflepuck;

import android.app.Activity;
import android.app.AppComponentFactory;
import android.app.Application;
import android.os.Bundle;

public final class WidescreenComponentFactory extends AppComponentFactory {
    @Override
    public Application instantiateApplication(ClassLoader cl, String className)
            throws InstantiationException, IllegalAccessException, ClassNotFoundException {
        Application app = super.instantiateApplication(cl, className);
        app.registerActivityLifecycleCallbacks(new Application.ActivityLifecycleCallbacks() {
            @Override
            public void onActivityCreated(Activity activity, Bundle savedInstanceState) {
                SaveBackupManager.restoreIfCorrupt(activity);
                DisplayCutoutHelper.applyEdgeToEdge(activity);
            }

            @Override
            public void onActivityStarted(Activity activity) {
                DisplayCutoutHelper.applyEdgeToEdge(activity);
            }

            @Override
            public void onActivityResumed(Activity activity) {
                DisplayCutoutHelper.applyEdgeToEdge(activity);
            }

            @Override
            public void onActivityPaused(Activity activity) {
                SaveBackupManager.backup(activity);
            }

            @Override
            public void onActivityStopped(Activity activity) {
                SaveBackupManager.backup(activity);
            }

            @Override
            public void onActivitySaveInstanceState(Activity activity, Bundle outState) {}

            @Override
            public void onActivityDestroyed(Activity activity) {
                SaveBackupManager.backup(activity);
            }
        });
        return app;
    }
}
