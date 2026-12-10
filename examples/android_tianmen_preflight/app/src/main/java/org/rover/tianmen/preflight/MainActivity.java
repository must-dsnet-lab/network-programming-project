package org.rover.tianmen.preflight;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.pm.ApplicationInfo;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.net.Uri;
import android.os.Bundle;
import android.util.Log;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public final class MainActivity extends Activity {
    private static final String TAG = "TianmenPreflight";
    private static final int PICK_PROFILE = 1;
    private static final int MAX_PROFILE_BYTES = 16_384;
    private static final int DEFAULT_UDP_PORT = 19474;
    private static final int BACKGROUND = Color.rgb(20, 34, 36);
    private static final int SURFACE = Color.rgb(32, 50, 53);
    private static final int TEXT = Color.rgb(236, 242, 235);
    private static final int MUTED = Color.rgb(181, 201, 193);
    private static final int ACCENT = Color.rgb(224, 180, 107);
    private static final int PASS = Color.rgb(172, 220, 194);
    private static final int FAIL = Color.rgb(255, 183, 164);

    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private TextView profileStatus;
    private TextView simulationStatus;
    private TextView tlsStatus;
    private TextView udpStatus;
    private Button importButton;
    private Button runButton;
    private String accountProfile;
    private boolean working;
    private boolean destroyed;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().setStatusBarColor(BACKGROUND);
        getWindow().setNavigationBarColor(BACKGROUND);

        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(BACKGROUND);
        scroll.setFitsSystemWindows(true);
        LinearLayout page = column(24);
        scroll.addView(page);
        setContentView(scroll);

        add(page, title("天门山 · 安卓真机预检", 26), 4);
        add(page, label("验证短途仿真和 Windows 局域网连接。", 15), 8);

        LinearLayout actions = card();
        add(page, actions, 20);
        importButton = button("导入账号服务配置", false);
        importButton.setOnClickListener(view -> pickProfile());
        add(actions, importButton, 0);
        profileStatus = label("导入 tianmen-accounts.json 后可检测网络。", 14);
        add(actions, profileStatus, 6);
        runButton = button("开始预检", true);
        runButton.setOnClickListener(view -> runPreflight(null, DEFAULT_UDP_PORT));
        add(actions, runButton, 14);

        LinearLayout results = card();
        add(page, results, 14);
        simulationStatus = addResult(results, "短途仿真", 0);
        tlsStatus = addResult(results, "账号服务 TLS", 14);
        udpStatus = addResult(results, "UDP 往返", 14);

        if (savedInstanceState != null) {
            accountProfile = savedInstanceState.getString("accountProfile");
            if (accountProfile != null) {
                showStatus(profileStatus, "账号服务配置已载入。", MUTED);
            }
        } else if ((getApplicationInfo().flags & ApplicationInfo.FLAG_DEBUGGABLE) != 0
                && getIntent().getBooleanExtra("run_preflight", false)) {
            // USB automation reads only a public profile staged in this app's private files.
            runPreflight("preflight-profile.json", getIntent().getIntExtra("probe_port", DEFAULT_UDP_PORT));
        }
    }

    @Override
    protected void onSaveInstanceState(Bundle outState) {
        super.onSaveInstanceState(outState);
        outState.putString("accountProfile", accountProfile);
    }

    private void pickProfile() {
        if (working) {
            return;
        }
        Intent picker = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        picker.addCategory(Intent.CATEGORY_OPENABLE);
        picker.setType("*/*");
        try {
            startActivityForResult(picker, PICK_PROFILE);
        } catch (ActivityNotFoundException | SecurityException error) {
            showStatus(profileStatus, "无法打开文件选择器。", FAIL);
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent result) {
        super.onActivityResult(requestCode, resultCode, result);
        if (requestCode != PICK_PROFILE || resultCode != RESULT_OK || result == null || working) {
            return;
        }
        Uri uri = result.getData();
        if (uri == null) {
            return;
        }
        accountProfile = null;
        setWorking(true);
        showStatus(profileStatus, "正在读取配置…", MUTED);
        showStatus(tlsStatus, "待检测", MUTED);
        showStatus(udpStatus, "待检测", MUTED);
        worker.execute(() -> {
            try (InputStream input = getContentResolver().openInputStream(uri)) {
                String profile = readProfile(input);
                post(() -> {
                    accountProfile = profile;
                    showStatus(profileStatus, "账号服务配置已载入。", MUTED);
                    setWorking(false);
                });
            } catch (IOException | SecurityException error) {
                post(() -> {
                    showStatus(profileStatus, "配置读取失败。请选择开发端生成的 tianmen-accounts.json。", FAIL);
                    setWorking(false);
                });
            }
        });
    }

    private static String readProfile(InputStream input) throws IOException {
        if (input == null) {
            throw new IOException("Account profile is unavailable");
        }
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        byte[] buffer = new byte[4096];
        int count;
        while ((count = input.read(buffer)) != -1) {
            if (bytes.size() + count > MAX_PROFILE_BYTES) {
                throw new IOException("Account profile is too large");
            }
            bytes.write(buffer, 0, count);
        }
        if (bytes.size() == 0) {
            throw new IOException("Account profile is empty");
        }
        return StandardCharsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(bytes.toByteArray())).toString();
    }

    private void runPreflight(String stagedFile, int probePort) {
        if (working) {
            return;
        }
        String importedProfile = accountProfile;
        setWorking(true);
        showStatus(simulationStatus, "正在启动 Python 仿真…", MUTED);
        showStatus(tlsStatus, "待检测", MUTED);
        showStatus(udpStatus, "待检测", MUTED);
        worker.execute(() -> {
            try {
                String profile = importedProfile;
                if (stagedFile != null) {
                    try (FileInputStream input = openFileInput(stagedFile)) {
                        profile = readProfile(input);
                        String stagedProfile = profile;
                        post(() -> {
                            accountProfile = stagedProfile;
                            showStatus(profileStatus, "已通过 USB 载入账号服务配置。", MUTED);
                        });
                    } catch (IOException error) {
                        post(() -> showStatus(profileStatus, "USB 测试配置读取失败。", FAIL));
                    }
                }
                PyObject preflight = null;
                try {
                    synchronized (Python.class) {
                        if (!Python.isStarted()) {
                            Python.start(new AndroidPlatform(getApplicationContext()));
                        }
                    }
                    preflight = Python.getInstance().getModule("preflight");
                    JSONObject result = new JSONObject(preflight.callAttr("run_simulation").toString());
                    boolean passed = Boolean.TRUE.equals(result.opt("ok"));
                    Log.i(TAG, "simulation=" + verdict(passed));
                    post(() -> showResult(simulationStatus, passed, result.optString("detail")));
                } catch (RuntimeException | JSONException error) {
                    Log.e(TAG, "simulation=FAIL " + error.getClass().getSimpleName());
                    post(() -> showResult(simulationStatus, false, "无法运行短途仿真。"));
                }
                if (preflight == null || profile == null || Thread.currentThread().isInterrupted()) {
                    Log.i(TAG, "network=SKIPPED");
                    post(() -> {
                        showStatus(tlsStatus, "未执行", MUTED);
                        showStatus(udpStatus, "未执行", MUTED);
                    });
                    return;
                }
                checkNetwork(preflight, profile, probePort);
            } finally {
                post(() -> setWorking(false));
            }
        });
    }

    private void checkNetwork(PyObject preflight, String profile, int probePort) {
        post(() -> {
            showStatus(tlsStatus, "正在通过 Wi-Fi 检测…", MUTED);
            showStatus(udpStatus, "正在检测…", MUTED);
        });
        try {
            JSONObject result = new JSONObject(preflight.callAttr("check_network", profile, probePort).toString());
            boolean tlsPassed = Boolean.TRUE.equals(result.opt("tls_ok"));
            boolean udpPassed = Boolean.TRUE.equals(result.opt("udp_ok"));
            Log.i(TAG, "tls=" + verdict(tlsPassed) + " udp=" + verdict(udpPassed));
            post(() -> {
                showResult(tlsStatus, tlsPassed, result.optString("tls_detail"));
                showResult(udpStatus, udpPassed, result.optString("udp_detail"));
            });
        } catch (RuntimeException | JSONException error) {
            Log.e(TAG, "tls=FAIL udp=FAIL " + error.getClass().getSimpleName());
            post(() -> {
                showResult(tlsStatus, false, "无法读取 TLS 检测结果。");
                showResult(udpStatus, false, "无法读取 UDP 检测结果。");
            });
        }
    }

    private void setWorking(boolean value) {
        working = value;
        importButton.setEnabled(!value);
        runButton.setEnabled(!value);
        runButton.setText(value ? "正在处理…" : "开始预检");
    }

    private void post(Runnable update) {
        runOnUiThread(() -> {
            if (!destroyed && !isFinishing()) {
                update.run();
            }
        });
    }

    @Override
    protected void onDestroy() {
        destroyed = true;
        worker.shutdownNow();
        super.onDestroy();
    }

    private static String verdict(boolean passed) {
        return passed ? "PASS" : "FAIL";
    }

    private static void showStatus(TextView view, String text, int color) {
        view.setText(text);
        view.setTextColor(color);
    }

    private static void showResult(TextView view, boolean passed, String detail) {
        String result = passed ? "已通过" : "未通过";
        showStatus(view, detail.isEmpty() ? result : result + "\n" + detail, passed ? PASS : FAIL);
    }

    private TextView addResult(LinearLayout card, String name, int gap) {
        add(card, title(name, 16), gap);
        TextView result = label("待检测", 14);
        result.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        add(card, result, 4);
        return result;
    }

    private LinearLayout column(int padding) {
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        int inset = dp(padding);
        layout.setPadding(inset, inset, inset, inset);
        return layout;
    }

    private LinearLayout card() {
        LinearLayout layout = column(16);
        layout.setBackground(rounded(SURFACE));
        return layout;
    }

    private Button button(String text, boolean primary) {
        Button button = new Button(this);
        button.setAllCaps(false);
        button.setText(text);
        button.setTextSize(16);
        button.setTextColor(primary ? BACKGROUND : TEXT);
        button.setMinHeight(dp(48));
        int fill = primary ? ACCENT : Color.rgb(62, 84, 79);
        button.setBackground(new RippleDrawable(ColorStateList.valueOf(0x30FFFFFF), rounded(fill), null));
        return button;
    }

    private GradientDrawable rounded(int color) {
        GradientDrawable drawable = new GradientDrawable();
        drawable.setColor(color);
        drawable.setCornerRadius(dp(10));
        return drawable;
    }

    private TextView title(String text, int size) {
        TextView view = label(text, size);
        view.setTextColor(TEXT);
        view.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        return view;
    }

    private TextView label(String text, int size) {
        TextView view = new TextView(this);
        showStatus(view, text, MUTED);
        view.setTextSize(size);
        return view;
    }

    private void add(LinearLayout parent, View view, int gap) {
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        params.topMargin = dp(gap);
        parent.addView(view, params);
    }

    private int dp(int size) {
        return Math.round(size * getResources().getDisplayMetrics().density);
    }
}
