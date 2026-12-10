package com.aghartastudio.googleplay.shufflepuck;

import android.app.Activity;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;

final class SaveBackupManager {
    private static final String PRIMARY_NAME = "data.dat";
    private static final String BACKUP_NAME = "data.dat.bak";

    private SaveBackupManager() {}

    static void restoreIfCorrupt(Activity activity) {
        try {
            File filesDir = activity.getFilesDir();
            File primary = new File(filesDir, PRIMARY_NAME);
            File backup = new File(filesDir, BACKUP_NAME);
            if ((!primary.exists() || primary.length() == 0)
                    && backup.exists() && backup.length() > 0) {
                copyAtomic(backup, primary);
            }
        } catch (Throwable ignored) {
        }
    }

    static void backup(Activity activity) {
        try {
            File filesDir = activity.getFilesDir();
            File primary = new File(filesDir, PRIMARY_NAME);
            File backup = new File(filesDir, BACKUP_NAME);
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
}
