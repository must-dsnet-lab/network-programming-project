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
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.InputType;
import android.util.Log;
import android.view.MotionEvent;
import android.view.View;
import android.view.WindowManager;
import android.view.inputmethod.InputMethodManager;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.io.InputStream;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public final class GuestActivity extends Activity {
    private static final String TAG = "TianmenGuest";
    private static final int PICK_ACCOUNT = 1;
    private static final int PICK_INVITE = 2;
    private static final int MAX_FILE_BYTES = 16_384;
    private static final int POLL_MS = 65;
    private static final int LEFT = 0;
    private static final int RIGHT = 1;
    private static final int FORWARD = 2;
    private static final int BRAKE = 3;
    private static final int REVERSE = 4;
    private static final int BACKGROUND = Color.rgb(20, 34, 36);
    private static final int SURFACE = Color.rgb(32, 50, 53);
    private static final int CONTROL = Color.rgb(62, 84, 79);
    private static final int TEXT = Color.rgb(236, 242, 235);
    private static final int MUTED = Color.rgb(181, 201, 193);
    private static final int ACCENT = Color.rgb(224, 180, 107);
    private static final int GOOD = Color.rgb(172, 220, 194);
    private static final int FAIL = Color.rgb(255, 183, 164);

    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final int[] fingers = {-1, -1, -1, -1, -1};
    private final Button[] touchButtons = new Button[fingers.length];
    private final Runnable pollTask = this::poll;
    private PyObject guest;  // The worker owns the Python bridge.
    private ScrollView lobby;
    private LinearLayout driving;
    private DriveMap map;
    private TextView accountInfo;
    private TextView inviteInfo;
    private TextView lobbyNotice;
    private TextView dashboard;
    private TextView driveNotice;
    private EditText username;
    private EditText password;
    private Button importAccount;
    private Button importInvite;
    private Button register;
    private Button login;
    private Button join;
    private Button park;
    private Button cargo;
    private Button leave;
    private CheckBox resetFault;
    private boolean profileReady;
    private boolean invitationReady;
    private boolean signedIn;
    private boolean working;
    private boolean roomTracked;
    private boolean joined;
    private boolean leaving;
    private boolean canDrive;
    private boolean resumed;
    private boolean reading;
    private boolean roadShown;
    private boolean joinedLogged;
    private boolean movedLogged;
    private boolean settledLogged;
    private boolean destroyed;
    private String notice = "";

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().setStatusBarColor(BACKGROUND);
        getWindow().setNavigationBarColor(BACKGROUND);
        FrameLayout page = new FrameLayout(this);
        page.setBackgroundColor(BACKGROUND);
        page.setFitsSystemWindows(true);
        lobby = buildLobby();
        driving = buildDriving();
        page.addView(lobby);
        page.addView(driving);
        driving.setVisibility(View.GONE);
        setContentView(page);
        updateButtons();
        if (isDebuggable() && getIntent().getBooleanExtra("load_test_files", false)) {
            loadTestFiles();
        }
    }

    private ScrollView buildLobby() {
        ScrollView scroll = new ScrollView(this);
        LinearLayout content = column(18);
        scroll.addView(content);
        content.setFocusableInTouchMode(true);
        add(content, label("天门山 · 局域网运输", 26, TEXT, true), 0);

        LinearLayout accounts = card();
        add(content, accounts, 14);
        add(accounts, label("玩家账号", 17, TEXT, true), 0);
        importAccount = button("导入账号服务配置", false);
        importAccount.setOnClickListener(view -> pick(PICK_ACCOUNT));
        add(accounts, importAccount, 8);
        accountInfo = label("选择开发端提供的 tianmen-accounts.json。", 14, MUTED, false);
        add(accounts, accountInfo, 6);
        LinearLayout fields = row();
        username = field("用户名", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD);
        password = field("密码", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        fillRow(fields, username, 0);
        fillRow(fields, password, 8);
        add(accounts, fields, 6);
        LinearLayout accountButtons = row();
        login = button("登录", true);
        register = button("注册并登录", false);
        login.setOnClickListener(view -> signIn(false));
        register.setOnClickListener(view -> signIn(true));
        fillRow(accountButtons, login, 0);
        fillRow(accountButtons, register, 8);
        add(accounts, accountButtons, 6);

        LinearLayout room = card();
        add(content, room, 12);
        add(room, label("加入 Windows 房间", 17, TEXT, true), 0);
        importInvite = button("导入房间邀请", false);
        importInvite.setOnClickListener(view -> pick(PICK_INVITE));
        add(room, importInvite, 8);
        inviteInfo = label("选择 Windows 房主发来的 .rover-room。", 14, MUTED, false);
        add(room, inviteInfo, 6);
        resetFault = new CheckBox(this);
        resetFault.setText("重连时显式复位本车");
        resetFault.setTextColor(MUTED);
        add(room, resetFault, 4);
        join = button("加入房间", true);
        join.setOnClickListener(view -> joinRoom());
        add(room, join, 4);
        lobbyNotice = label("", 14, MUTED, false);
        lobbyNotice.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        add(content, lobbyNotice, 8);
        return scroll;
    }

    private LinearLayout buildDriving() {
        LinearLayout panel = column(10);
        LinearLayout header = row();
        dashboard = label("正在进入房间…", 18, TEXT, true);
        fillRow(header, dashboard, 0);
        leave = button("退出房间", false);
        leave.setOnClickListener(view -> exitRoom());
        header.addView(leave, new LinearLayout.LayoutParams(dp(114), dp(46)));
        add(panel, header, 0);
        map = new DriveMap(this);
        panel.addView(map, new LinearLayout.LayoutParams(-1, 0, 1f));
        driveNotice = label("", 14, MUTED, false);
        add(panel, driveNotice, 6);

        LinearLayout touch = row();
        LinearLayout steering = row();
        addTouch(steering, LEFT, "左转", 0, false);
        addTouch(steering, RIGHT, "右转", 6, false);
        fillRow(touch, steering, 0);
        LinearLayout operations = row();
        park = button("解除驻车", false);
        cargo = button("装卸货", false);
        park.setOnClickListener(view -> vehicleAction("park"));
        cargo.setOnClickListener(view -> vehicleAction("cargo"));
        fillRow(operations, park, 0);
        fillRow(operations, cargo, 6);
        fillRow(touch, operations, 15);
        LinearLayout pedals = row();
        addTouch(pedals, REVERSE, "倒车", 0, false);
        addTouch(pedals, BRAKE, "制动", 6, false);
        addTouch(pedals, FORWARD, "油门", 6, true);
        fillRow(touch, pedals, 15);
        add(panel, touch, 6);
        return panel;
    }

    private void addTouch(LinearLayout group, int control, String name, int gap, boolean primary) {
        Button button = button(name, primary);
        touchButtons[control] = button;
        button.setOnTouchListener((view, event) -> {
            if (!mayDrive()) return false;
            switch (event.getActionMasked()) {
                case MotionEvent.ACTION_DOWN:
                    fingers[control] = event.getPointerId(0);
                    button.setPressed(true);
                    break;
                case MotionEvent.ACTION_POINTER_UP:
                    if (event.getPointerId(event.getActionIndex()) != fingers[control]) break;
                    releaseButton(control);
                    break;
                case MotionEvent.ACTION_UP:
                    releaseButton(control);
                    button.performClick();
                    break;
                case MotionEvent.ACTION_CANCEL:
                    releaseButton(control);
                    break;
                default:
                    break;
            }
            return true;
        });
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(0, dp(60), 1f);
        params.leftMargin = dp(gap);
        group.addView(button, params);
    }

    private void pick(int requestCode) {
        if (working) return;
        Intent picker = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        picker.addCategory(Intent.CATEGORY_OPENABLE);
        picker.setType("*/*");
        try {
            startActivityForResult(picker, requestCode);
        } catch (ActivityNotFoundException | SecurityException error) {
            show(lobbyNotice, "无法打开系统文件选择器。", FAIL);
        }
    }

    @Override
    protected void onActivityResult(int code, int result, Intent data) {
        super.onActivityResult(code, result, data);
        if ((code != PICK_ACCOUNT && code != PICK_INVITE) || result != RESULT_OK || data == null) return;
        Uri selected = data.getData();
        if (selected == null) return;
        setWorking(true);
        worker.execute(() -> {
            try (InputStream file = getContentResolver().openInputStream(selected)) {
                JSONObject resultJson = request(code == PICK_ACCOUNT ? "configure" : "invite", readDocument(file));
                post(() -> applyImport(code, resultJson));
            } catch (IOException | RuntimeException error) {
                post(() -> show(lobbyNotice, "读取文件失败。请核对文件类型及大小后重试。", FAIL));
            } finally {
                post(() -> setWorking(false));
            }
        });
    }

    private void applyImport(int code, JSONObject result) {
        if (!passed(result)) {
            show(lobbyNotice, message(result), FAIL);
            return;
        }
        if (code == PICK_ACCOUNT) {
            profileReady = true;
            signedIn = false;
            show(accountInfo, "账号服务已配置，请登录。", GOOD);
        } else {
            invitationReady = true;
            show(inviteInfo, "房主 " + result.optString("host") + " · " + result.optString("seat") + " 车", GOOD);
        }
        show(lobbyNotice, "", MUTED);
    }

    private void signIn(boolean createAccount) {
        String name = username.getText().toString().trim();
        String secret = password.getText().toString();
        if (name.isEmpty() || secret.isEmpty()) {
            show(lobbyNotice, "请填写用户名和密码。", FAIL);
            return;
        }
        password.setText("");
        hideKeyboard();
        signedIn = false;
        show(accountInfo, createAccount ? "正在注册并登录…" : "正在登录…", MUTED);
        show(lobbyNotice, "", MUTED);
        setWorking(true);
        worker.execute(() -> {
            JSONObject result = createAccount ? request("register", name, secret) : null;
            if (!createAccount || passed(result)) result = request("login", name, secret);
            JSONObject reply = result;
            post(() -> {
                signedIn = passed(reply);
                if (signedIn) {
                    show(accountInfo, "已登录 " + reply.optString("username"), GOOD);
                    debug("login=PASS");
                } else {
                    show(accountInfo, "账号服务已配置，请登录。", MUTED);
                    show(lobbyNotice, message(reply), FAIL);
                    debug("login=FAIL");
                }
                setWorking(false);
            });
        });
    }

    private void joinRoom() {
        if (!signedIn || !invitationReady || roomTracked) return;
        boolean reset = resetFault.isChecked();
        resetFault.setChecked(false);
        hideKeyboard();
        setWorking(true);
        worker.execute(() -> {
            JSONObject result = request("join", reset);
            post(() -> {
                if (passed(result)) {
                    roomTracked = true;
                    joined = false;
                    leaving = false;
                    canDrive = false;
                    roadShown = false;
                    joinedLogged = false;
                    movedLogged = false;
                    settledLogged = false;
                    notice = "";
                    map.setRoad(null);
                    map.setSnapshot(new JSONObject());
                    show(dashboard, "正在进入房间…", TEXT);
                    show(driveNotice, "正在验证座位和驾驶连接。", MUTED);
                    lobby.setVisibility(View.GONE);
                    driving.setVisibility(View.VISIBLE);
                    getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                    queuePoll();
                } else {
                    show(lobbyNotice, message(result), FAIL);
                }
                setWorking(false);
            });
        });
    }

    private void poll() {
        if (!roomTracked || !resumed || destroyed || reading) return;
        reading = true;
        boolean active = mayDrive();
        double steering = active ? (held(LEFT) ? 1 : 0) - (held(RIGHT) ? 1 : 0) : 0;
        boolean brake = !active || held(BRAKE) || (held(FORWARD) && held(REVERSE));
        boolean reverse = !brake && held(REVERSE);
        double throttle = !brake && (held(FORWARD) || reverse) ? 0.50 : 0.0;
        boolean needsRoad = !roadShown;
        worker.execute(() -> {
            request("input", throttle, brake ? 1.0 : 0.0, steering, reverse);
            JSONObject state = request("state");
            JSONObject road = needsRoad && state.optJSONObject("view") != null ? roadData() : null;
            post(() -> {
                reading = false;
                if (!roomTracked) return;
                if (road != null) {
                    map.setRoad(road);
                    roadShown = true;
                }
                renderState(state);
                queuePoll();
            });
        });
    }

    private void renderState(JSONObject state) {
        String status = state.optString("status", "failed");
        if ("failed".equals(status) || "closed".equals(status) || "idle".equals(status)) {
            if (!state.has("status")) worker.execute(() -> request("close"));
            String detail = state.optString("message", "failed".equals(status) ? "连接已中断，请重新加入。" : "已退出房间。");
            if (!state.has("username")) {
                signedIn = false;
                show(accountInfo, "登录已过期，请重新登录。", MUTED);
            }
            debug("room=" + ("failed".equals(status) ? "FAIL" : "CLOSED"));
            showLobby(detail, "failed".equals(status));
            return;
        }
        JSONObject view = state.optJSONObject("view");
        if (view == null) return;
        map.setSnapshot(state);
        String seat = state.optString("seat");
        JSONObject world = object(view, "state");
        JSONObject car = object(object(world, "vehicles"), seat);
        JSONObject controls = object(view, "controls");
        JSONObject mine = object(controls, seat);
        boolean receiving = mine.optBoolean("receiving");
        JSONObject peer = object(controls, "A".equals(seat) ? "B" : "A");
        JSONObject result = world.optJSONObject("result");
        joined = "joined".equals(status);
        boolean started = world.optDouble("elapsed_s", 0.0) > 0 || peer.optBoolean("receiving");
        boolean previouslyControllable = canDrive;
        canDrive = started && receiving && !mine.optBoolean("fault_latched") && result == null;
        if (previouslyControllable && !canDrive) clearTouches();
        if (receiving && !joinedLogged) {
            joinedLogged = true;
            debug("room=JOINED seat=" + ("A".equals(seat) ? "A" : "B"));
        }
        JSONObject truck = object(car, "truck");
        double speed = truck.optDouble("speed_mps", 0.0);
        if (canDrive && speed > 0.04 && !movedLogged) {
            movedLogged = true;
            debug("drive=MOVED seat=" + ("A".equals(seat) ? "A" : "B"));
        }
        double health = object(car, "impact").optDouble("health", 100.0);
        boolean parked = car.optBoolean("parking_brake");
        String trip = switch (world.optString("route")) {
            case "short" -> "短途";
            case "medium" -> "中途";
            case "long" -> "长途";
            default -> "运输";
        };
        String direction = truck.optBoolean("reversing") ? "倒车" : "前进";
        show(dashboard, String.format(Locale.ROOT, "%s车 · %s   %.1f km/h   耐久 %.0f%%   %s",
                seat, trip, speed * 3.6, health, parked ? "驻车" : direction), TEXT);
        park.setText(parked ? "解除驻车" : "驻车");
        String current = state.optString("feedback");
        if (!current.isEmpty()) notice = current;
        String guidance;
        if (leaving) {
            guidance = "正在退出房间，等待房主确认。";
        } else if (result != null) {
            guidance = String.format(Locale.ROOT, "%s · 用时 %.1f 秒",
                    result.optBoolean("succeeded") ? "运输完成" : "运输未完成", result.optDouble("elapsed_s", 0.0));
            if (!settledLogged) {
                settledLogged = true;
                debug("room=SETTLED");
            }
        } else if (mine.optBoolean("fault_latched")) {
            guidance = "本车已保护停车，可退出后勾选显式复位再加入。";
        } else if (!receiving) {
            guidance = "正在等待房主确认驾驶通道。";
        } else if (!started) {
            guidance = "等待另一台设备就绪。";
        } else if (car.optBoolean("cargo_serviced")) {
            guidance = "本车装卸已完成，等待房间结算。";
        } else {
            String destination = "A".equals(seat) ? "工程站卸货" : "出发站装货";
            guidance = parked ? "已驻车 · 可在装卸区操作，或解除驻车继续前往" + destination + "。"
                    : "前往" + destination + "，到站后停稳并驻车。";
        }
        show(driveNotice, notice.isEmpty() || result != null || leaving ? guidance : guidance + "  " + notice,
                result != null && result.optBoolean("succeeded") ? GOOD : MUTED);
        updateButtons();
    }

    private void vehicleAction(String action) {
        if (!mayDrive()) return;
        worker.execute(() -> {
            JSONObject reply = request("action", action);
            if (!passed(reply)) {
                post(() -> {
                    notice = message(reply);
                    show(driveNotice, notice, FAIL);
                });
            }
        });
    }

    private void exitRoom() {
        if (!roomTracked || leaving) return;
        leaving = true;
        clearTouches();
        show(driveNotice, "正在退出房间…", MUTED);
        updateButtons();
        boolean hadJoined = joined;
        worker.execute(() -> {
            request("input", 0.0, 1.0, 0.0, false);
            JSONObject result = request(hadJoined ? "leave" : "close");
            if (!passed(result)) {
                post(() -> {
                    leaving = false;
                    notice = message(result);
                    updateButtons();
                });
            }
        });
    }

    private void showLobby(String detail, boolean failure) {
        roomTracked = false;
        canDrive = false;
        clearTouches();
        driving.setVisibility(View.GONE);
        lobby.setVisibility(View.VISIBLE);
        getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        show(lobbyNotice, detail, failure ? FAIL : MUTED);
        updateButtons();
    }

    private void queuePoll() {
        handler.removeCallbacks(pollTask);
        if (roomTracked && resumed && !destroyed) handler.postDelayed(pollTask, POLL_MS);
    }

    private boolean held(int control) {
        return fingers[control] >= 0;
    }

    private boolean mayDrive() {
        return roomTracked && canDrive && resumed && hasWindowFocus() && !leaving;
    }

    private void releaseButton(int control) {
        fingers[control] = -1;
        touchButtons[control].setPressed(false);
    }

    private void clearTouches() {
        Arrays.fill(fingers, -1);
        for (Button button : touchButtons) button.setPressed(false);
    }

    private void suspendInput() {
        clearTouches();
        if (roomTracked && !destroyed) {
            worker.execute(() -> request("input", 0.0, 1.0, 0.0, false));
        }
        updateButtons();
    }

    @Override
    protected void onResume() {
        super.onResume();
        resumed = true;
        queuePoll();
        updateButtons();
    }

    @Override
    protected void onPause() {
        resumed = false;
        handler.removeCallbacks(pollTask);
        suspendInput();
        super.onPause();
    }

    @Override
    public void onWindowFocusChanged(boolean focus) {
        super.onWindowFocusChanged(focus);
        if (touchButtons[0] == null || destroyed) return;
        if (focus) updateButtons();
        else suspendInput();
    }

    @Override
    public void onBackPressed() {
        if (roomTracked) exitRoom();
        else super.onBackPressed();
    }

    @Override
    protected void onDestroy() {
        destroyed = true;
        handler.removeCallbacks(pollTask);
        worker.execute(() -> {
            if (guest != null) request("close");
        });
        worker.shutdown();
        super.onDestroy();
    }

    private void loadTestFiles() {
        setWorking(true);
        worker.execute(() -> {
            try (InputStream profile = openFileInput("tianmen-accounts.json");
                    InputStream invite = openFileInput("tianmen-room.rover-room")) {
                JSONObject account = request("configure", readDocument(profile));
                JSONObject invitation = request("invite", readDocument(invite));
                post(() -> {
                    applyImport(PICK_ACCOUNT, account);
                    applyImport(PICK_INVITE, invitation);
                });
                try (InputStream credentials = openFileInput("tianmen-test-login.json")) {
                    JSONObject testLogin = new JSONObject(readDocument(credentials));
                    post(() -> {
                        username.setText(testLogin.optString("username"));
                        password.setText(testLogin.optString("password"));
                    });
                } catch (FileNotFoundException ignored) {
                    // The test operator can also fill the fields manually.
                }
            } catch (IOException | JSONException error) {
                post(() -> show(lobbyNotice, "无法读取 USB 测试文件。", FAIL));
            } finally {
                deleteFile("tianmen-test-login.json");
                post(() -> setWorking(false));
            }
        });
    }

    private PyObject session() {
        if (guest == null) {
            synchronized (Python.class) {
                if (!Python.isStarted()) {
                    Python.start(new AndroidPlatform(getApplicationContext()));
                }
            }
            guest = Python.getInstance().getModule("guest")
                    .callAttr("GuestSession", getCacheDir().getAbsolutePath());
        }
        return guest;
    }

    private JSONObject request(String action, Object... arguments) {
        try {
            return new JSONObject(session().callAttr(action, arguments).toString());
        } catch (RuntimeException | JSONException error) {
            debug("bridge=FAIL operation=" + action + " type=" + error.getClass().getSimpleName());
            JSONObject failure = new JSONObject();
            try {
                failure.put("message", "设备处理请求失败，请重新尝试。");
            } catch (JSONException ignored) {
                // A fixed string is always valid JSON content.
            }
            return failure;
        }
    }

    private JSONObject roadData() {
        try {
            String data = session().callAttr("map_data").toString();
            return "null".equals(data) ? null : new JSONObject(data);
        } catch (RuntimeException | JSONException error) {
            return null;
        }
    }

    private static String readDocument(InputStream file) throws IOException {
        if (file == null) throw new IOException("Document unavailable");
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        byte[] block = new byte[4096];
        int read;
        while ((read = file.read(block)) != -1) {
            if (bytes.size() + read > MAX_FILE_BYTES) throw new IOException("Document too large");
            bytes.write(block, 0, read);
        }
        if (bytes.size() == 0) throw new IOException("Document empty");
        return StandardCharsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(bytes.toByteArray())).toString();
    }

    private static JSONObject object(JSONObject parent, String name) {
        JSONObject value = parent.optJSONObject(name);
        return value == null ? new JSONObject() : value;
    }

    private static boolean passed(JSONObject result) {
        return result.optBoolean("ok");
    }

    private static String message(JSONObject result) {
        return result.optString("message", "操作未成功，请重试。");
    }

    private void setWorking(boolean value) {
        working = value;
        updateButtons();
    }

    private void updateButtons() {
        importAccount.setEnabled(!working);
        importInvite.setEnabled(!working);
        login.setEnabled(profileReady && !working);
        register.setEnabled(profileReady && !working);
        join.setEnabled(signedIn && invitationReady && !working);
        resetFault.setEnabled(invitationReady && !working);
        boolean enabled = mayDrive();
        for (Button button : touchButtons) button.setEnabled(enabled);
        park.setEnabled(enabled);
        cargo.setEnabled(enabled);
        leave.setEnabled(!leaving);
    }

    private void post(Runnable action) {
        runOnUiThread(() -> {
            if (!destroyed && !isFinishing()) action.run();
        });
    }

    private void hideKeyboard() {
        View focus = getCurrentFocus();
        if (focus != null) {
            getSystemService(InputMethodManager.class).hideSoftInputFromWindow(focus.getWindowToken(), 0);
            focus.clearFocus();
        }
    }

    private boolean isDebuggable() {
        return (getApplicationInfo().flags & ApplicationInfo.FLAG_DEBUGGABLE) != 0;
    }

    private void debug(String entry) {
        if (isDebuggable()) Log.i(TAG, entry);
    }

    private LinearLayout column(int padding) {
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        int inset = dp(padding);
        layout.setPadding(inset, inset, inset, inset);
        layout.setMotionEventSplittingEnabled(true);
        return layout;
    }

    private LinearLayout row() {
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.HORIZONTAL);
        layout.setGravity(android.view.Gravity.CENTER_VERTICAL);
        layout.setMotionEventSplittingEnabled(true);
        return layout;
    }

    private LinearLayout card() {
        LinearLayout layout = column(12);
        layout.setBackground(rounded(SURFACE));
        return layout;
    }

    private Button button(String name, boolean primary) {
        Button button = new Button(this);
        button.setText(name);
        button.setAllCaps(false);
        button.setTextColor(primary ? BACKGROUND : TEXT);
        button.setTextSize(15);
        button.setMinHeight(dp(48));
        button.setMinimumWidth(0);
        button.setMinWidth(0);
        button.setPadding(dp(4), 0, dp(4), 0);
        button.setBackground(new RippleDrawable(ColorStateList.valueOf(0x55FFFFFF),
                rounded(primary ? ACCENT : CONTROL), null));
        return button;
    }

    private EditText field(String hint, int type) {
        EditText edit = new EditText(this);
        edit.setHint(hint);
        edit.setInputType(type);
        edit.setSingleLine(true);
        edit.setTextColor(TEXT);
        edit.setHintTextColor(MUTED);
        edit.setSaveEnabled(false);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            edit.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        }
        return edit;
    }

    private GradientDrawable rounded(int color) {
        GradientDrawable drawable = new GradientDrawable();
        drawable.setColor(color);
        drawable.setCornerRadius(dp(8));
        return drawable;
    }

    private TextView label(String value, int size, int color, boolean bold) {
        TextView view = new TextView(this);
        view.setTextSize(size);
        if (bold) view.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        show(view, value, color);
        return view;
    }

    private static void show(TextView view, String text, int color) {
        view.setText(text);
        view.setTextColor(color);
    }

    private void add(LinearLayout parent, View child, int gap) {
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1, -2);
        params.topMargin = dp(gap);
        parent.addView(child, params);
    }

    private void fillRow(LinearLayout parent, View child, int gap) {
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(0, -2, 1f);
        params.leftMargin = dp(gap);
        parent.addView(child, params);
    }

    private int dp(int value) {
        return Math.round(getResources().getDisplayMetrics().density * value);
    }
}
