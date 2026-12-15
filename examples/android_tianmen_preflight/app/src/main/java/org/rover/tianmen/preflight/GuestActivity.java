package org.rover.tianmen.preflight;

import android.app.Activity;
import android.app.AlertDialog;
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
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Spinner;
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
import java.io.OutputStream;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public final class GuestActivity extends Activity {
    private static final String TAG = "TianmenGuest";
    private static final int PICK_ACCOUNT = 1;
    private static final int PICK_INVITE = 2;
    private static final int EXPORT_INVITE = 3;
    private static final int DEFAULT_ROOM_PORT = 19477;
    private static final String[] ROUTES = {"short", "medium", "long"};
    private static final String[] DIFFICULTIES = {"easy", "normal", "hard"};
    private static final String[] SEATS = {"A", "B"};
    private static final String[] FORWARD_SPEED_LIMITS = {"6 km/h", "14 km/h", "24 km/h", "36 km/h", "48 km/h"};
    private static final int MAX_FILE_BYTES = 16_384;
    private static final int POLL_MS = 65;
    private static final int HOST_LOBBY_POLL_MS = 500;
    private static final int LAN_CHECK_MS = 125;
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
    private final Runnable lanCheck = this::refreshLanAvailability;
    private final LanAddresses lan = new LanAddresses();
    private int forwardSpeedIndex = 2;
    private PyObject guest;  // The worker owns the Python bridge.
    private ScrollView lobby;
    private LinearLayout driving;
    private DriveMap map;
    private TextView accountInfo;
    private TextView inviteInfo;
    private TextView lobbyNotice;
    private TextView dashboard;
    private TextView driveNotice;
    private TextView hostInfo;
    private EditText username;
    private EditText password;
    private Button importAccount;
    private Button importInvite;
    private Button register;
    private Button login;
    private Button join;
    private Button resetGuest;
    private Button createRoom;
    private Button returnToHost;
    private Button resetHost;
    private Button closeHost;
    private Button exportInvite;
    private Button speedLimit;
    private Button park;
    private Button cargo;
    private Button leave;
    private LinearLayout driveControls;
    private LinearLayout recoveryBar;
    private TextView recoveryStatus;
    private Button reconnect;
    private Button resetAndReconnect;
    private boolean profileReady;
    private boolean invitationReady;
    private boolean signedIn;
    private boolean working;
    private boolean roomTracked;
    private boolean hosting;
    private boolean hostActive;
    private boolean hostClosing;
    private boolean hostReturnable;
    private boolean hostInviteReady;
    private boolean hostReconnect;
    private boolean guestReconnect;
    private boolean guestReconnectReady;
    private boolean resetRequired;
    private boolean recovering;
    private boolean recoveryReady;
    private boolean recoveryPending;
    private String retryError = "";
    private volatile boolean lanAvailable = true;
    private String hostedAddress = "";
    private Set<String> roomLocalAddresses = new HashSet<>();
    private Runnable stopLanObservation;
    private boolean joined;
    private boolean leaving;
    private boolean canDrive;
    private boolean resumed;
    private boolean reading;
    private long roomViewGeneration;
    private boolean roadShown;
    private boolean joinedLogged;
    private boolean movedLogged;
    private boolean settledLogged;
    private boolean destroyed;
    private String notice = "";
    private String invitationToSave;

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
        stopLanObservation = lan.observe(this, () -> handler.postAtFrontOfQueue(lanCheck));
        refreshLanAvailability();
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

        LinearLayout hostRoom = card();
        add(content, hostRoom, 12);
        add(hostRoom, label("创建房间", 17, TEXT, true), 0);
        hostInfo = label("登录后选择路线和座位，建房后可导出邀请。", 14, MUTED, false);
        add(hostRoom, hostInfo, 6);
        createRoom = button("创建房间", true);
        createRoom.setOnClickListener(view -> showCreateRoom());
        add(hostRoom, createRoom, 6);
        returnToHost = button("返回我的房间", true);
        returnToHost.setOnClickListener(view -> returnToHostRoom());
        add(hostRoom, returnToHost, 4);
        resetHost = button("复位并重连", true);
        resetHost.setOnClickListener(view -> resetFromLobby(true));
        add(hostRoom, resetHost, 4);
        closeHost = button("关闭自建房间", false);
        closeHost.setOnClickListener(view -> confirmCloseHost());
        add(hostRoom, closeHost, 4);

        LinearLayout room = card();
        add(content, room, 12);
        add(room, label("加入队友房间", 17, TEXT, true), 0);
        importInvite = button("导入房间邀请", false);
        importInvite.setOnClickListener(view -> pick(PICK_INVITE));
        add(room, importInvite, 8);
        inviteInfo = label("选择房主发来的 .rover-room。", 14, MUTED, false);
        add(room, inviteInfo, 6);
        join = button("加入房间", true);
        join.setOnClickListener(view -> joinRoom());
        add(room, join, 4);
        resetGuest = button("复位并重连", true);
        resetGuest.setOnClickListener(view -> resetFromLobby(false));
        add(room, resetGuest, 4);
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
        speedLimit = button("限速 " + FORWARD_SPEED_LIMITS[forwardSpeedIndex], false);
        speedLimit.setOnClickListener(view -> chooseForwardSpeed());
        header.addView(speedLimit, new LinearLayout.LayoutParams(dp(126), dp(46)));
        leave = button("退出房间", false);
        leave.setOnClickListener(view -> exitRoom());
        header.addView(leave, new LinearLayout.LayoutParams(dp(114), dp(46)));
        add(panel, header, 0);
        exportInvite = button("导出房间邀请", false);
        exportInvite.setOnClickListener(view -> exportHostInvite());
        add(panel, exportInvite, 4);
        map = new DriveMap(this);
        panel.addView(map, new LinearLayout.LayoutParams(-1, 0, 1f));
        driveNotice = label("", 14, MUTED, false);
        add(panel, driveNotice, 6);

        driveControls = row();
        LinearLayout steering = row();
        addTouch(steering, LEFT, "左转", 0, false);
        addTouch(steering, RIGHT, "右转", 6, false);
        fillRow(driveControls, steering, 0);
        LinearLayout operations = row();
        park = button("解除驻车", false);
        cargo = button("装卸货", false);
        park.setOnClickListener(view -> vehicleAction("park"));
        cargo.setOnClickListener(view -> vehicleAction("cargo"));
        fillRow(operations, park, 0);
        fillRow(operations, cargo, 6);
        fillRow(driveControls, operations, 15);
        LinearLayout pedals = row();
        addTouch(pedals, REVERSE, "倒车", 0, false);
        addTouch(pedals, BRAKE, "制动", 6, false);
        addTouch(pedals, FORWARD, "油门", 6, true);
        fillRow(driveControls, pedals, 15);
        add(panel, driveControls, 6);

        // Replace just the pedals and steering. Keep the last road view and camera in place.
        recoveryBar = row();
        recoveryBar.setBackground(rounded(SURFACE));
        recoveryBar.setPadding(dp(14), dp(6), dp(6), dp(6));
        recoveryStatus = label("", 17, FAIL, true);
        recoveryStatus.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_ASSERTIVE);
        fillRow(recoveryBar, recoveryStatus, 0);
        reconnect = button("重连本局", true);
        reconnect.setOnClickListener(view -> retryDrive(false));
        recoveryBar.addView(reconnect, new LinearLayout.LayoutParams(dp(146), dp(48)));
        // Separate buttons prevent an in-flight tap on retry from also consenting to reset.
        resetAndReconnect = button("复位并重连", true);
        resetAndReconnect.setOnClickListener(view -> retryDrive(true));
        recoveryBar.addView(resetAndReconnect, new LinearLayout.LayoutParams(dp(146), dp(48)));
        recoveryBar.setVisibility(View.GONE);
        add(panel, recoveryBar, 6);
        return panel;
    }

    private void chooseForwardSpeed() {
        clearTouches();
        new AlertDialog.Builder(this).setTitle("前进限速")
                .setSingleChoiceItems(FORWARD_SPEED_LIMITS, forwardSpeedIndex, (dialog, choice) -> {
                    forwardSpeedIndex = choice;
                    speedLimit.setText("限速 " + FORWARD_SPEED_LIMITS[choice]);
                    dialog.dismiss();
                }).setNegativeButton("取消", null).show();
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
        if (code == EXPORT_INVITE) {
            finishExport(result == RESULT_OK && data != null ? data.getData() : null);
            return;
        }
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

    private void showCreateRoom() {
        if (!signedIn || working || hostActive || roomTracked) return;
        List<LanAddresses.Address> addresses = lan.available(this);
        if (addresses.isEmpty()) {
            show(lobbyNotice, "未发现可用的局域网 IPv4。连接 Wi-Fi 或有线网后重试。", FAIL);
            return;
        }
        boolean chooseAddress = addresses.size() > 1;
        String[] addressLabels = new String[addresses.size() + (chooseAddress ? 1 : 0)];
        int offset = chooseAddress ? 1 : 0;
        if (chooseAddress) addressLabels[0] = "请选择队友可访问的网卡";
        for (int i = 0; i < addresses.size(); i++) addressLabels[i + offset] = addresses.get(i).label;

        LinearLayout options = column(20);
        Spinner network = choice(options, "局域网地址", addressLabels, 0);
        Spinner route = choice(options, "路线", new String[]{"短途 · 775 米", "中途 · 1875 米", "长途 · 5900 米"}, 0);
        Spinner difficulty = choice(options, "难度", new String[]{"简单", "普通", "困难"}, 1);
        Spinner seat = choice(options, "驾驶座位", new String[]{"A 车 · 上山卸货", "B 车 · 下山装货"}, 0);
        add(options, label("房间基准端口", 14, TEXT, false), 8);
        EditText port = field("房间基准端口", InputType.TYPE_CLASS_NUMBER);
        port.setText(String.valueOf(DEFAULT_ROOM_PORT));
        add(options, port, 4);

        ScrollView scroll = new ScrollView(this);
        scroll.addView(options);
        scroll.setFocusableInTouchMode(true);
        AlertDialog dialog = new AlertDialog.Builder(this)
                .setTitle("创建房间").setView(scroll)
                .setNegativeButton("取消", null).setPositiveButton("创建房间", null).create();
        dialog.show();
        dialog.getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_HIDDEN);
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(view -> {
            int index = network.getSelectedItemPosition() - offset;
            if (index < 0) {
                network.performClick();
                return;
            }
            int base;
            try {
                base = Integer.parseInt(port.getText().toString().trim());
            } catch (NumberFormatException error) {
                base = 0;
            }
            if (base < 1024 || base > 65532) {
                port.setError("请输入 1024 至 65532");
                return;
            }
            String ip = addresses.get(index).ip;
            List<LanAddresses.Address> current = lan.available(this);
            boolean available = current.stream().anyMatch(address -> address.ip.equals(ip));
            dialog.dismiss();
            if (!available || (!chooseAddress && current.size() > 1)) {
                show(lobbyNotice, "网卡地址已变化，请重新选择后创建房间。", FAIL);
                showCreateRoom();
                return;
            }
            requestDrive(true, "host", ip, base, SEATS[seat.getSelectedItemPosition()],
                    ROUTES[route.getSelectedItemPosition()], DIFFICULTIES[difficulty.getSelectedItemPosition()]);
        });
    }

    private Spinner choice(LinearLayout parent, String title, String[] choices, int select) {
        add(parent, label(title, 14, TEXT, false), 8);
        Spinner spinner = new Spinner(this);
        spinner.setContentDescription(title);
        ArrayAdapter<String> items = new ArrayAdapter<>(this, android.R.layout.simple_spinner_item, choices);
        items.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        spinner.setAdapter(items);
        spinner.setSelection(select);
        add(parent, spinner, 4);
        return spinner;
    }

    private void returnToHostRoom() {
        if (!hostReturnable || !lanAvailable || !signedIn || working || resetRequired) return;
        requestDrive(true, "return_to_host");
    }

    private void resetFromLobby(boolean owner) {
        if (working || !signedIn || roomTracked || !lanAvailable || !resetRequired) return;
        if (owner ? !hostReconnect || !hostReturnable : !guestReconnect || !guestReconnectReady) return;
        requestDrive(owner, "reconnect", true);
    }

    private void confirmCloseHost() {
        if (!hostActive || hostClosing || working) return;
        new AlertDialog.Builder(this).setTitle("关闭自建房间")
                .setMessage("关闭后队友将断开。若本局尚未结算，只会留下中止记录。想让队友继续驾驶，请保留房间。")
                .setNegativeButton("取消", null)
                .setPositiveButton("关闭房间", (dialog, which) -> {
                    setWorking(true);
                    worker.execute(() -> {
                        JSONObject result = request("close");
                        JSONObject state = request("state");
                        post(() -> {
                            updateHostState(state);
                            String status = hostActive ? "正在关闭自建房间，等待房间服务结束。" : "已关闭自建房间。";
                            String warning = state.optString("archive_warning");
                            if (!passed(result)) {
                                show(lobbyNotice, message(result), FAIL);
                            } else if (!hostActive && !warning.isEmpty()) {
                                show(lobbyNotice, warning, FAIL);
                            } else {
                                show(lobbyNotice, status, MUTED);
                            }
                            setWorking(false);
                            queuePoll();
                        });
                    });
                }).show();
    }

    private void exportHostInvite() {
        if (!hosting || !hostInviteReady || working || leaving) return;
        clearTouches();
        setWorking(true);
        worker.execute(() -> {
            JSONObject reply = request("host_invite");
            post(() -> {
                if (!passed(reply) || reply.optString("invitation").isEmpty()) {
                    show(driveNotice, message(reply), FAIL);
                    setWorking(false);
                    return;
                }
                invitationToSave = reply.optString("invitation");
                Intent picker = new Intent(Intent.ACTION_CREATE_DOCUMENT);
                picker.addCategory(Intent.CATEGORY_OPENABLE);
                picker.setType("application/vnd.rover.room");
                picker.putExtra(Intent.EXTRA_TITLE,
                        "tianmen-" + reply.optString("host") + "-" + reply.optString("seat") + ".rover-room");
                try {
                    startActivityForResult(picker, EXPORT_INVITE);
                } catch (ActivityNotFoundException | SecurityException error) {
                    invitationToSave = null;
                    show(driveNotice, "无法打开系统保存窗口。", FAIL);
                    setWorking(false);
                }
            });
        });
    }

    private void finishExport(Uri uri) {
        String payload = invitationToSave;
        invitationToSave = null;
        if (uri == null || payload == null) {
            setWorking(false);
            return;
        }
        worker.execute(() -> {
            boolean saved = false;
            try (OutputStream file = getContentResolver().openOutputStream(uri)) {
                if (file == null) throw new IOException("Document unavailable");
                file.write(payload.getBytes(StandardCharsets.UTF_8));
                file.flush();
                saved = true;
            } catch (IOException | RuntimeException error) {
                saved = false;
            }
            boolean success = saved;
            post(() -> {
                notice = success ? "已保存邀请，请单独发给队友。" : "邀请保存失败，请换一个位置重试。";
                show(driveNotice, notice, success ? GOOD : FAIL);
                setWorking(false);
            });
        });
    }

    private void applyImport(int code, JSONObject result) {
        if (!passed(result)) {
            show(lobbyNotice, message(result), FAIL);
            return;
        }
        if (!hostActive) resetRequired = false;
        if (code == PICK_ACCOUNT) {
            profileReady = true;
            signedIn = false;
            guestReconnect = false;
            show(accountInfo, "账号服务已配置，请登录。", GOOD);
        } else {
            invitationReady = true;
            guestReconnect = false;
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
        if (!signedIn || !invitationReady || roomTracked || working || hostActive || !lanAvailable
                || guestReconnect && !guestReconnectReady) return;
        if (!resetRequired) requestDrive(false, "join");
    }

    private void retryDrive(boolean reset) {
        if (working || !roomTracked || !recovering || !recoveryReady || reset != resetRequired) return;
        refreshLanAvailability();
        if (!lanAvailable || !signedIn) return;
        clearTouches();
        retryError = "";
        roomViewGeneration++;
        setWorking(true);
        worker.execute(() -> {
            JSONObject result = request("reconnect", reset);
            JSONObject state = request("state");
            post(() -> {
                if (!passed(result)) retryError = message(result);
                renderState(state);
                setWorking(false);
                queuePoll();
            });
        });
    }

    private void requestDrive(boolean ownsRoom, String action, Object... arguments) {
        boolean creating = "host".equals(action);
        String roomAddress = creating ? (String) arguments[0] : hostedAddress;
        Set<String> local = localAddresses();
        if (local.isEmpty() || ownsRoom && !local.contains(roomAddress)) {
            show(lobbyNotice, "本机局域网地址不可用，请恢复网络后重试。", FAIL);
            refreshLanAvailability();
            return;
        }
        hideKeyboard();
        setWorking(true);
        worker.execute(() -> {
            request("set_lan_available", true);
            JSONObject result = request(action, arguments);
            JSONObject state = passed(result) ? null : request("state");
            post(() -> {
                if (passed(result)) {
                    if (ownsRoom) hostedAddress = roomAddress;
                    roomLocalAddresses = local;
                    lanAvailable = true;
                    showDriving(ownsRoom, creating);
                    refreshLanAvailability();
                } else {
                    updateHostState(state);
                    show(lobbyNotice, message(result), FAIL);
                }
                setWorking(false);
            });
        });
    }

    private void showDriving(boolean ownsRoom, boolean creating) {
        roomViewGeneration++;
        roomTracked = true;
        hosting = ownsRoom;
        recovering = recoveryPending = recoveryReady = false;
        retryError = "";
        hostInviteReady = false;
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
        show(dashboard, creating ? "正在创建房间…" : "正在进入房间…", TEXT);
        show(driveNotice, creating ? "正在准备房间和邀请。" : "正在核对本局和驾驶连接，请稍候。", MUTED);
        lobby.setVisibility(View.GONE);
        driving.setVisibility(View.VISIBLE);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        queuePoll();
    }

    private void poll() {
        if ((!roomTracked && !hostActive && !guestReconnect) || !resumed || destroyed || reading) return;
        boolean tracking = roomTracked;
        if ((!tracking || recovering) && working) {
            queuePoll();
            return;
        }
        long generation = roomViewGeneration;
        reading = true;
        boolean active = mayDrive();
        double steering = active ? (held(LEFT) ? 1 : 0) - (held(RIGHT) ? 1 : 0) : 0;
        boolean brake = !active || held(BRAKE) || (held(FORWARD) && held(REVERSE));
        boolean reverse = !brake && held(REVERSE);
        double throttle = brake ? 0.0 : held(FORWARD) ? 1.0 : reverse ? 0.50 : 0.0;
        int speedBand = (forwardSpeedIndex + 1) * 20;
        boolean needsRoad = tracking && !roadShown;
        worker.execute(() -> {
            if (tracking && lanAvailable) request("input", throttle, brake ? 1.0 : 0.0, steering, reverse, speedBand);
            JSONObject state = request("state");
            JSONObject road = needsRoad && state.optJSONObject("view") != null ? roadData() : null;
            post(() -> {
                reading = false;
                if (generation == roomViewGeneration) {
                    if (tracking) {
                        if (road != null) {
                            map.setRoad(road);
                            roadShown = true;
                        }
                        renderState(state);
                    } else if (!working && state.has("host_active")) {
                        boolean hadHost = hostActive;
                        boolean reconnectWasReady = guestReconnectReady || hostReconnect && hostReturnable;
                        updateHostState(state);
                        if (hadHost && !hostActive) {
                            String warning = state.optString("archive_warning");
                            show(lobbyNotice, warning.isEmpty() ? "自建房间已关闭。" : warning,
                                    warning.isEmpty() ? MUTED : FAIL);
                        } else if (!reconnectWasReady && (guestReconnectReady || hostReconnect && hostReturnable)) {
                            show(lobbyNotice, state.optString("message", "可以使用原房间信息手动重连本局。"),
                                    resetRequired ? FAIL : ACCENT);
                        }
                        updateButtons();
                    }
                }
                queuePoll();
            });
        });
    }

    private void renderState(JSONObject state) {
        if (!state.has("status")) {
            clearTouches();
            canDrive = false;
            show(driveNotice, "暂时无法读取房间状态，已停止操作。", FAIL);
            updateButtons();
            return;
        }
        updateHostState(state);
        boolean wasRecovering = recovering;
        recovering = state.optBoolean("recovery_active");
        if (recovering) {
            clearTouches();
            joined = canDrive = leaving = false;
            notice = "";
            recoveryReady = state.optBoolean("recovery_ready");
            recoveryPending = state.optBoolean("recovery_pending");
            if (!state.has("username")) {
                signedIn = false;
                show(accountInfo, "登录已过期，请重新登录原账号。", MUTED);
            }
            String detail = state.optString("message", "请检查局域网和房间状态，再重连本局。");
            if (!retryError.isEmpty()) detail = retryError;
            if (!lanAvailable) {
                if (!hosting) detail = "本机局域网已断开，请恢复网络。";
                else if (resetRequired) detail = "房间已暂停。恢复建房时的局域网地址后，请点「复位并重连」。";
                else detail = "房间已暂停，请恢复建房时的局域网地址。";
            }
            if (!signedIn) detail = "登录已过期，请返回大厅重新登录原账号。";
            show(driveNotice, detail, FAIL);
            updateButtons();
            return;
        }
        if (wasRecovering) {
            retryError = "";
            roomLocalAddresses = localAddresses();
            clearTouches();
        }
        String status = state.optString("status", "failed");
        if ("failed".equals(status) || "closed".equals(status) || "idle".equals(status)) {
            String detail = state.optString("message", "failed".equals(status) ? "连接已中断，请重新加入。" : "已退出房间。");
            if (!state.has("username")) {
                signedIn = false;
                show(accountInfo, "登录已过期，请重新登录。", MUTED);
            }
            debug("room=" + ("failed".equals(status) ? "FAIL" : "CLOSED"));
            showLobby(detail, "failed".equals(status) || guestReconnect || hostReconnect);
            String title = state.optString("departure_title");
            if (!title.isEmpty() && resumed && !isFinishing()) {
                String warning = state.optString("archive_warning");
                new AlertDialog.Builder(this).setTitle(title)
                        .setMessage(warning.isEmpty() ? detail : detail + "\n" + warning)
                        .setPositiveButton("知道了", null).show();
            }
            return;
        }
        JSONObject view = state.optJSONObject("view");
        if (view == null) {
            updateButtons();
            return;
        }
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
        boolean takingSeat = mine.optBoolean("left");
        String pauseReason = view.optString("pause_reason", "");
        boolean paused = !pauseReason.isEmpty() && !"null".equals(pauseReason);
        boolean previouslyControllable = canDrive;
        canDrive = started && receiving && !takingSeat && !paused && !mine.optBoolean("fault_latched") && result == null;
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
        } else if (paused) {
            guidance = "host_network_unavailable".equals(pauseReason) ? "房主网络中断，房间已暂停。"
                    : "双方驾驶通道中断，房间已暂停，等待驾驶员重连。";
        } else if (mine.optBoolean("fault_latched")) {
            guidance = "本车已保护停车，正在确认驾驶权限。";
        } else if (takingSeat) {
            guidance = "本车正在由 AI 停稳，等待交还驾驶权。";
        } else if (!receiving) {
            guidance = "正在核对本车驾驶权限。";
        } else if (!started) {
            guidance = hosting ? "等待队友加入。可以导出邀请发给队友。" : "等待另一台设备就绪。";
        } else if (car.optBoolean("cargo_serviced")) {
            guidance = "本车装卸已完成，等待房间结算。";
        } else {
            String destination = "A".equals(seat) ? "工程站卸货" : "出发站装货";
            guidance = parked ? "已驻车 · 可在装卸区操作，或解除驻车继续前往" + destination + "。"
                    : "前往" + destination + "，到站后停稳并驻车。";
        }
        if (started && result == null && !leaving && !paused) {
            if (peer.optBoolean("ai")) guidance += "  队友车辆由 AI 代驾。";
            else if (peer.optBoolean("fault_latched")) guidance += "  队友已保护停车，等待队友复位。";
            else if (!peer.optBoolean("connected")) guidance += "  队友连接已中断。";
        }
        String archiveWarning = state.optString("archive_warning");
        if (!archiveWarning.isEmpty() && !leaving) guidance += "  " + archiveWarning;
        show(driveNotice, notice.isEmpty() || result != null || leaving ? guidance : guidance + "  " + notice,
                paused ? FAIL : result != null && result.optBoolean("succeeded") ? GOOD : MUTED);
        updateButtons();
    }

    private void vehicleAction(String action) {
        if (!mayDrive()) return;
        worker.execute(() -> {
            if (!lanAvailable) return;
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
        if (!roomTracked || leaving || working) return;
        if (recovering || !lanAvailable) {
            // Offline is not consent to hand the seat to AI or close a hosted room.
            clearTouches();
            roomViewGeneration++;
            setWorking(true);
            worker.execute(() -> {
                JSONObject result = request("dismiss_recovery");
                JSONObject state = request("state");
                post(() -> {
                    if (passed(result)) {
                        updateHostState(state);
                        showLobby(signedIn ? "房间信息已保留，可手动重连本局。" : "请重新登录原账号。", false);
                    } else {
                        renderState(state);
                    }
                    setWorking(false);
                    queuePoll();
                });
            });
            return;
        }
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
        roomViewGeneration++;
        roomTracked = false;
        recovering = recoveryPending = recoveryReady = false;
        retryError = "";
        hosting = false;
        hostInviteReady = false;
        leaving = false;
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
        if (resumed && !destroyed && (roomTracked || hostActive || guestReconnect)) {
            handler.postDelayed(pollTask, roomTracked ? POLL_MS : HOST_LOBBY_POLL_MS);
        }
    }

    private boolean held(int control) {
        return fingers[control] >= 0;
    }

    private boolean mayDrive() {
        return roomTracked && canDrive && lanAvailable && resumed && hasWindowFocus() && !leaving && !working;
    }

    private Set<String> localAddresses() {
        Set<String> addresses = new HashSet<>();
        for (LanAddresses.Address address : lan.available(this)) addresses.add(address.ip);
        return addresses;
    }

    private void refreshLanAvailability() {
        if (destroyed) return;
        // The room can run while a picker is open or its owner is in the lobby.
        // Keep the fallback independent of driving snapshots and onPause().
        handler.removeCallbacks(lanCheck);
        Set<String> current = localAddresses();
        boolean ownsRoom = hosting || hostActive;
        boolean available = ownsRoom ? current.contains(hostedAddress)
                : roomTracked && !recovering ? roomLocalAddresses.stream().anyMatch(current::contains) : !current.isEmpty();
        if (roomTracked || hostActive || guestReconnect) {
            handler.postDelayed(lanCheck, available ? LAN_CHECK_MS : HOST_LOBBY_POLL_MS);
        }
        if (available == lanAvailable) return;
        lanAvailable = available;
        retryError = "";
        if (!available) {
            clearTouches();
            canDrive = false;
            if (roomTracked) show(driveNotice, ownsRoom ? "房主网络中断，正在暂停房间。"
                    : "本机局域网中断，正在停车并断开驾驶。", FAIL);
        }
        if (roomTracked || hostActive || guestReconnect) {
            worker.execute(() -> request("set_lan_available", available));
        }
        updateButtons();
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
        refreshLanAvailability();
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
        else if (hostActive) confirmCloseHost();
        else super.onBackPressed();
    }

    @Override
    protected void onDestroy() {
        destroyed = true;
        if (stopLanObservation != null) stopLanObservation.run();
        handler.removeCallbacks(lanCheck);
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

    private void updateHostState(JSONObject state) {
        hostActive = state.optBoolean("host_active");
        hostClosing = state.optBoolean("host_closing");
        hostReturnable = state.optBoolean("host_returnable");
        hostInviteReady = state.optBoolean("host_invite_ready");
        hostReconnect = state.optBoolean("host_reconnect");
        guestReconnect = state.optBoolean("guest_reconnect");
        guestReconnectReady = state.optBoolean("guest_reconnect_ready");
        resetRequired = state.optBoolean("reset_required");
    }

    private void updateButtons() {
        importAccount.setEnabled(!working);
        importInvite.setEnabled(!working);
        login.setEnabled(profileReady && !working);
        register.setEnabled(profileReady && !working);
        join.setText(guestReconnect ? "重连本局" : "加入房间");
        boolean canJoin = signedIn && invitationReady && !working && !hostActive && lanAvailable
                && (!guestReconnect || guestReconnectReady);
        boolean needsGuestReset = guestReconnect && resetRequired;
        join.setVisibility(needsGuestReset ? View.GONE : View.VISIBLE);
        join.setEnabled(canJoin && !needsGuestReset);
        resetGuest.setVisibility(needsGuestReset ? View.VISIBLE : View.GONE);
        resetGuest.setEnabled(canJoin && needsGuestReset);
        createRoom.setEnabled(signedIn && !working && !hostActive && lanAvailable);
        createRoom.setVisibility(hostActive ? View.GONE : View.VISIBLE);
        String status = hostClosing ? "正在关闭自建房间。"
                : hostActive && !lanAvailable ? "房间已暂停，请恢复建房时使用的局域网地址。"
                : hostReconnect && hostReturnable ? "房间已保留，请手动重连本局。"
                : hostActive ? "这台设备的房间还在运行。"
                : "登录后选择路线和座位，建房后可导出邀请。";
        show(hostInfo, status, hostActive && !hostClosing ? GOOD : MUTED);
        boolean needsHostReset = hostReconnect && resetRequired;
        returnToHost.setVisibility(!needsHostReset && (hostReturnable || hostReconnect) ? View.VISIBLE : View.GONE);
        returnToHost.setText(hostReconnect ? "重连本局" : "返回我的房间");
        boolean canReturn = hostReturnable && lanAvailable && signedIn && !working;
        returnToHost.setEnabled(canReturn && !needsHostReset);
        resetHost.setVisibility(needsHostReset ? View.VISIBLE : View.GONE);
        resetHost.setEnabled(canReturn && needsHostReset);
        closeHost.setVisibility(hostActive && !roomTracked ? View.VISIBLE : View.GONE);
        closeHost.setEnabled(!working && !hostClosing);
        exportInvite.setVisibility(hosting ? View.VISIBLE : View.GONE);
        exportInvite.setEnabled(hostInviteReady && !leaving && !working && !recovering);
        speedLimit.setEnabled(joined && !leaving && !working);
        boolean enabled = mayDrive();
        for (Button button : touchButtons) button.setEnabled(enabled);
        park.setEnabled(enabled);
        cargo.setEnabled(enabled);
        driveControls.setVisibility(recovering ? View.GONE : View.VISIBLE);
        recoveryBar.setVisibility(recovering ? View.VISIBLE : View.GONE);
        if (recovering) {
            String hint = !signedIn ? "登录已过期" : !lanAvailable ? "网络已断开" : recoveryPending ? "正在重连…"
                    : resetRequired ? "本车已保护停车" : "驾驶连接已中断";
            if (!hint.contentEquals(recoveryStatus.getText())) show(recoveryStatus, hint, FAIL);
            boolean ready = recoveryReady && lanAvailable && signedIn && !working;
            reconnect.setVisibility(resetRequired ? View.GONE : View.VISIBLE);
            resetAndReconnect.setVisibility(resetRequired ? View.VISIBLE : View.GONE);
            reconnect.setEnabled(ready && !resetRequired);
            resetAndReconnect.setEnabled(ready && resetRequired);
            (resetRequired ? resetAndReconnect : reconnect).setAlpha(ready ? 1f : 0.5f);
        }
        leave.setText(recovering ? "返回大厅" : "退出房间");
        leave.setEnabled(!leaving && !working);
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
