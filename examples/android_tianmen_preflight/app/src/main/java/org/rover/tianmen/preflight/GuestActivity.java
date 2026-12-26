package org.rover.tianmen.preflight;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.ClipboardManager;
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
import android.os.PersistableBundle;
import android.text.InputType;
import android.util.Log;
import android.widget.Toast;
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

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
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
    private static final int PICK_CA = 4;
    private static final int DEFAULT_ROOM_PORT = 19477;
    private static final String[] ROUTES = {"short", "medium", "long"};
    private static final String[] DIFFICULTIES = {"easy", "normal", "hard"};
    private static final String[] SEATS = {"A", "B"};
    private static final int EXPORT_CSV = 5;
    private static final int MAX_FILE_BYTES = 16_384;
    private static final int HOST_LOBBY_POLL_MS = 500;
    private static final int LAN_CHECK_MS = 125;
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
    private final Runnable pollTask = this::poll;
    private final Runnable lanCheck = this::refreshLanAvailability;
    private final LanAddresses lan = new LanAddresses();
    private FrameLayout page, roadSpace;
    private TransportHome home;
    private TextView lobbyTitle;
    private LinearLayout hostCard, joinCard;
    private LocalTrip offline;
    private View records;
    private boolean accountOnly, onlineHistoryPending;
    private String accountName = "";
    private PyObject local;
    private DrivePane pane;
    private SeatCommand input = SeatCommand.BRAKE;
    private AlertDialog driveMenu;
    private long noticeUntil;
    private int recordGeneration;
    private PyObject guest;  // The worker owns the Python bridge.
    private ScrollView lobby;
    private LinearLayout driving;
    private TextView accountInfo;
    private TextView serverInfo;
    private String[] servers = new String[0];
    private LinearLayout loginForm;
    private Button switchServer;
    private Button refreshServer;
    private Button logout;
    private TextView inviteInfo;
    private TextView lobbyNotice;
    private TextView driveNotice;
    private TextView hostInfo;
    private EditText username;
    private EditText password;
    private Button importAccount;
    private Button importInvite;
    private Button manualInvite;
    private EditText manualCertificate;
    private EditText roomCode;
    private Button joinByCode;
    private Button register;
    private Button login;
    private Button join;
    private Button resetGuest;
    private Button createRoom;
    private Button returnToHost;
    private Button resetHost;
    private Button closeHost;
    private Button exportInvite;
    private LinearLayout inviteBar;
    private Button copyCode;
    private Button refreshCode;
    private boolean codeRequested;
    private boolean codePending;
    private boolean codeAvailable;
    private String invitationCode = "";
    private String codeError = "";
    private Button leave;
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
        page = new FrameLayout(this);
        page.setBackgroundColor(BACKGROUND);
        page.setFitsSystemWindows(true);
        lobby = buildLobby();
        driving = buildDriving();
        home = new TransportHome(this, new TransportHome.Actions() {
            public void drive(String route, String difficulty, String seat, boolean both) {
                startOffline(route, difficulty, seat, both);
            }
            public void network(boolean account) { openNetwork(account); }
            public void records() { openRecords(false); }
            public void exit() { confirmExit(); }
        });
        page.addView(home);
        page.addView(lobby);
        lobby.setVisibility(View.GONE);
        page.addView(driving);
        driving.setVisibility(View.GONE);
        setContentView(page);
        stopLanObservation = lan.observe(this, () -> handler.postAtFrontOfQueue(lanCheck));
        refreshLanAvailability();
        updateButtons();
        if (isDebuggable() && getIntent().getBooleanExtra("load_test_files", false)) {
            home.setVisibility(View.GONE);
            lobby.setVisibility(View.VISIBLE);
            loadTestFiles();
        }
    }

    private void mainMenu() {
        if (roomTracked || offline != null) return;
        hideKeyboard();
        password.setText("");
        onlineHistoryPending = false;
        recordGeneration++;
        if (records != null) page.removeView(records);
        records = null;
        lobby.setVisibility(View.GONE);
        home.home();
        home.setVisibility(View.VISIBLE);
        updateButtons();
    }

    private void openNetwork(boolean account) {
        if (working || offline != null || roomTracked) return;
        mainMenu();
        accountOnly = account;
        home.setVisibility(View.GONE);
        lobby.setVisibility(View.VISIBLE);
        lobby.scrollTo(0, 0);
        updateButtons();
        refreshServers(-1);
    }

    private void startOffline(String route, String difficulty, String seat, boolean both) {
        if (roomTracked || offline != null || destroyed) return;
        if (working) {
            toast("正在处理上一项请求，请稍候。");
            return;
        }
        if (hostActive) {
            toast("自建房间仍在运行，请先在局域网联机中关闭房间。");
            return;
        }
        home.setVisibility(View.GONE);
        offline = new LocalTrip(this, worker, this::localCall, () -> {
            page.removeView(offline);
            offline = null;
            mainMenu();
        }, home, route, difficulty, seat, both);
        page.addView(offline);
    }

    private void confirmExit() {
        if (hostActive) { confirmCloseHost(); return; }
        new AlertDialog.Builder(this).setTitle("退出天门山运输？")
            .setNegativeButton("取消", null).setPositiveButton("退出游戏", (d, b) -> finish()).show();
    }

    private void networkMenu() {
        if (!roomTracked || leaving || destroyed || (driveMenu != null && driveMenu.isShowing())) return;
        if (recovering) {
            driveMenu = new AlertDialog.Builder(this).setTitle("驾驶连接已中断")
                .setMessage("返回大厅只保留本局信息。若要交给 AI 或与队友一起结束本局，请先重连，再确认离开。")
                .setNegativeButton("留在驾驶室", null)
                .setPositiveButton("返回大厅", (d,b) -> exitRoom()).show();
            return;
        }
        suspendInput();
        worker.execute(() -> request("menu", true));
        showNetworkDialog(new AlertDialog.Builder(this).setTitle("局域网联机   ·   本车制动中")
            .setItems(new String[]{"继续驾驶","房间信息","操作说明","暂时离开房间"}, (d, item) -> {
                if (item == 1 || item == 2) {
                    String info = hosting ? "本机为房主" : "本机为队友";
                    info += invitationCode.isEmpty() ? "" : "\n邀请口令   " + invitationCode;
                    info += "\n打开菜单后本车制动，停稳后驻车。房间继续运行。";
                    showNetworkDialog(new AlertDialog.Builder(this).setTitle(item == 1 ? "房间信息" : "操作说明")
                        .setMessage(item == 1 ? info : TransportHome.HELP)
                        .setPositiveButton("继续驾驶", null).show());
                } else if (item == 3) {
                    showNetworkDialog(new AlertDialog.Builder(this).setTitle("暂时离开房间？")
                        .setMessage("运输开始后，由 AI 接替已离开的驾驶席。双方都主动离开将结束本局。")
                        .setNegativeButton("继续驾驶", null)
                        .setPositiveButton("确认离开", (v,b) -> exitRoom()).show());
                }
            }).show());
    }

    private void showNetworkDialog(AlertDialog dialog) {
        driveMenu = dialog;
        dialog.setOnDismissListener(d -> {
            // Opening a child dialog dismisses the old one. Keep braking across that handoff.
            if (destroyed || driveMenu != dialog) return;
            driveMenu = null;
            worker.execute(() -> request("menu", false));
            updateButtons();
        });
        updateButtons();
    }

    private void toast(String text) {
        Toast.makeText(this, text, Toast.LENGTH_LONG).show();
    }

    private void openRecords(boolean online) {
        if (working || roomTracked || offline != null) return;
        if (online && !signedIn) {
            openNetwork(false);
            onlineHistoryPending = true;
            return;
        }
        onlineHistoryPending = false;
        int generation = ++recordGeneration;
        setWorking(true);
        worker.execute(() -> {
            JSONObject reply = online ? request("history") : localCall("history");
            post(() -> {
                setWorking(false);
                if (generation != recordGeneration) return;
                if (!passed(reply)) {
                    if (reply.optBoolean("login_expired")) {
                        signedIn = false;
                        openNetwork(false);
                        onlineHistoryPending = true;
                    }
                    toast(message(reply));
                    return;
                }
                if (records != null) page.removeView(records);
                records = TripRecords.records(this, online, reply.optJSONArray("records"),
                        this::mainMenu, () -> openRecords(!online), this::exportCsv);
                page.addView(records);
                home.setVisibility(View.GONE);
                lobby.setVisibility(View.GONE);
            });
        });
    }

    private void exportCsv() {
        Intent create = new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                .setType("text/csv").putExtra(Intent.EXTRA_TITLE, "Tianmen-local.csv");
        try { startActivityForResult(create, EXPORT_CSV); }
        catch (ActivityNotFoundException e) { toast("请安装可保存文件的文档管理器。"); }
    }

    private void saveCsv(Uri target) {
        worker.execute(() -> {
            JSONObject reply = localCall("csv_export");
            if (!passed(reply)) { post(() -> toast(message(reply))); return; }
            try (OutputStream out = getContentResolver().openOutputStream(target, "wt")) {
                if (out == null) throw new IOException("Unavailable output");
                out.write(reply.optString("csv").getBytes(StandardCharsets.UTF_8));
            } catch (IOException | RuntimeException e) {
                post(() -> toast("未能导出本机记录，请检查保存位置。"));
                return;
            }
            post(() -> toast("本机记录已导出。"));
        });
    }

    private JSONObject localCall(String action, Object... args) {
        try {
            if (local == null) {
                ensurePython();
                local = Python.getInstance().getModule("local_delivery")
                    .callAttr("LocalDelivery", getFilesDir().getAbsolutePath());
            }
            return new JSONObject(local.callAttr(action, args).toString());
        } catch (RuntimeException | JSONException e) {
            debug("offline=FAIL operation=" + action + " type=" + e.getClass().getSimpleName());
            return new JSONObject();
        }
    }

    private void ensurePython() {
        synchronized (Python.class) {
            if (!Python.isStarted()) Python.start(new AndroidPlatform(getApplicationContext()));
        }
    }

    private ScrollView buildLobby() {
        ScrollView scroll = new ScrollView(this);
        LinearLayout content = column(18);
        scroll.addView(content);
        content.setFocusableInTouchMode(true);
        LinearLayout top = row();
        Button back = button("←  返回主菜单", false);
        back.setOnClickListener(v -> mainMenu());
        top.addView(back, dp(129), dp(46));
        lobbyTitle = label("   局域网联机", 21, TEXT, true);
        fillRow(top, lobbyTitle, 8);
        add(content, top, 0);

        LinearLayout accounts = card();
        add(content, accounts, 14);
        add(accounts, label("玩家账号", 17, TEXT, true), 0);
        serverInfo = label("", 14, MUTED, false);
        add(accounts, serverInfo, 6);
        LinearLayout serversRow = row();
        importAccount = button("导入服务配置", false);
        importAccount.setOnClickListener(view -> pick(PICK_ACCOUNT));
        switchServer = button("切换服务器", false);
        switchServer.setOnClickListener(view -> new AlertDialog.Builder(this)
                .setTitle("选择服务器 · 切换后需重新登录")
                .setItems(servers, (dialog, index) -> refreshServers(index))
                .setNegativeButton("取消", null).show());
        refreshServer = button("刷新状态", false);
        refreshServer.setOnClickListener(view -> refreshServers(-1));
        fillRow(serversRow, importAccount, 0);
        fillRow(serversRow, switchServer, 8);
        fillRow(serversRow, refreshServer, 8);
        add(accounts, serversRow, 8);
        accountInfo = label("首次连接请导入 tianmen-accounts.json。", 14, MUTED, false);
        add(accounts, accountInfo, 6);
        loginForm = column(0);
        add(accounts, loginForm, 0);
        LinearLayout fields = row();
        username = field("用户名", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD);
        password = field("密码", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        fillRow(fields, username, 0);
        fillRow(fields, password, 8);
        add(loginForm, fields, 6);
        LinearLayout accountButtons = row();
        login = button("登录", true);
        register = button("注册并登录", false);
        login.setOnClickListener(view -> signIn(false));
        register.setOnClickListener(view -> signIn(true));
        fillRow(accountButtons, login, 0);
        fillRow(accountButtons, register, 8);
        add(loginForm, accountButtons, 6);
        logout = button("退出登录 / 切换账号", false);
        logout.setOnClickListener(view -> {
            if (hostActive || invitationReady) {
                new AlertDialog.Builder(this).setTitle("退出登录")
                        .setMessage(hostActive ? "自建房间会保留，重新登录原账号后可返回。"
                                : "本机保存的本局邀请会清除，已保存的账号服务器会保留。")
                        .setNegativeButton("取消", null)
                        .setPositiveButton("退出登录", (dialog, which) -> signOut()).show();
            } else {
                signOut();
            }
        });
        add(accounts, logout, 6);

        LinearLayout hostRoom = hostCard = card();
        add(content, hostRoom, 12);
        add(hostRoom, label("创建房间", 17, TEXT, true), 0);
        hostInfo = label("", 14, MUTED, false);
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

        LinearLayout room = joinCard = card();
        add(content, room, 12);
        add(room, label("加入队友房间", 17, TEXT, true), 0);
        LinearLayout codeRow = row();
        // Keep the numeric keyboard without silently filtering pasted text before validation.
        roomCode = field("六位邀请口令", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        roomCode.setRawInputType(InputType.TYPE_CLASS_NUMBER);
        joinByCode = button("口令加入", true);
        joinByCode.setOnClickListener(view -> {
            String code = roomCode.getText().toString().trim();
            if (code.isEmpty() || code.length() > 100) {
                roomCode.setError("请输入六位数字");
                return;
            }
            requestDrive(false, "join_code", code);
        });
        fillRow(codeRow, roomCode, 0);
        fillRow(codeRow, joinByCode, 8);
        add(room, codeRow, 6);
        LinearLayout otherMethods = row();
        manualInvite = button("手动输入", false);
        manualInvite.setOnClickListener(view -> showManualInvite());
        importInvite = button("导入房间邀请", false);
        importInvite.setOnClickListener(view -> pick(PICK_INVITE));
        fillRow(otherMethods, manualInvite, 0);
        fillRow(otherMethods, importInvite, 8);
        add(room, otherMethods, 8);
        inviteInfo = label("口令由房主生成，双方需使用同一台账号服务器。", 14, MUTED, false);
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
        LinearLayout panel = column(0);
        panel.setBackgroundColor(BACKGROUND);
        inviteBar = row();
        copyCode = button("邀请口令", true);
        copyCode.setOnClickListener(view -> copyInviteCode());
        refreshCode = button("刷新口令", false);
        refreshCode.setOnClickListener(view -> issueInviteCode());
        exportInvite = button("导出房间邀请", false);
        exportInvite.setOnClickListener(view -> exportHostInvite());
        fillRow(inviteBar, copyCode, 0);
        fillRow(inviteBar, refreshCode, 8);
        fillRow(inviteBar, exportInvite, 8);
        add(panel, inviteBar, 4);
        roadSpace = new FrameLayout(this);
        panel.addView(roadSpace, new LinearLayout.LayoutParams(-1, 0, 1f));
        // Overlay occasional messages. Relayout of the GL surface used to move the
        // steering centre while a finger was turning it.
        LinearLayout messages = column(0);
        roadSpace.addView(messages, new FrameLayout.LayoutParams(-1, -2, android.view.Gravity.BOTTOM));
        driveNotice = label("", 14, MUTED, false);
        driveNotice.setGravity(android.view.Gravity.CENTER);
        driveNotice.setPadding(dp(8), dp(2), dp(8), dp(3));
        driveNotice.setBackgroundColor(0xee102326);
        driveNotice.setVisibility(View.GONE);
        add(messages, driveNotice, 0);
        recoveryBar = row();
        recoveryBar.setBackground(rounded(SURFACE));
        recoveryBar.setPadding(dp(3), dp(4), dp(3), dp(4));
        recoveryStatus = label("", 17, FAIL, true);
        recoveryStatus.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_ASSERTIVE);
        fillRow(recoveryBar, recoveryStatus, 0);
        leave = button("返回大厅", false);
        leave.setOnClickListener(v -> exitRoom());
        recoveryBar.addView(leave, new LinearLayout.LayoutParams(dp(85), dp(48)));
        reconnect = button("重连本局", true);
        reconnect.setOnClickListener(view -> retryDrive(false));
        recoveryBar.addView(reconnect, new LinearLayout.LayoutParams(dp(146), dp(48)));
        // Separate buttons prevent an in-flight tap on retry from also consenting to reset.
        resetAndReconnect = button("复位并重连", true);
        resetAndReconnect.setOnClickListener(view -> retryDrive(true));
        recoveryBar.addView(resetAndReconnect, new LinearLayout.LayoutParams(dp(146), dp(48)));
        recoveryBar.setVisibility(View.GONE);
        add(messages, recoveryBar, 0);
        return panel;
    }

    private void installPane(String seat, JSONObject road) {
        if (pane == null) {
            pane = new DrivePane(this, seat, false, new DrivePane.Listener() {
                @Override public void onInput(String driver, float throttle, float brake, float steer,
                                              boolean reverse, int limit, String gear) {
                    input = new SeatCommand(throttle, brake, steer, reverse, limit, gear);
                }
                @Override public void onAction(String driver, String action) { vehicleAction(action); }
                @Override public void onMenu(String driver) { networkMenu(); }
            });
            pane.setOnline(true);
            pane.setDrivingEnabled(false);
            roadSpace.addView(pane, 0, new FrameLayout.LayoutParams(-1, -1));
        }
        pane.setRoad(road);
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
        if (code == EXPORT_CSV) {
            if (result == RESULT_OK && data != null && data.getData() != null) saveCsv(data.getData());
            return;
        }
        if (code == EXPORT_INVITE) {
            finishExport(result == RESULT_OK && data != null ? data.getData() : null);
            return;
        }
        if ((code != PICK_ACCOUNT && code != PICK_INVITE && code != PICK_CA)
                || result != RESULT_OK || data == null) return;
        Uri selected = data.getData();
        if (selected == null) return;
        setWorking(true);
        worker.execute(() -> {
            try (InputStream file = getContentResolver().openInputStream(selected)) {
                String text = readDocument(file);
                if (code == PICK_CA) {
                    post(() -> {
                        if (manualCertificate != null) manualCertificate.setText(text);
                    });
                    return;
                }
                JSONObject resultJson = request(code == PICK_ACCOUNT ? "configure" : "invite", text);
                post(() -> applyImport(code, resultJson));
                if (code == PICK_ACCOUNT && passed(resultJson)) detectServer();
            } catch (IOException | RuntimeException error) {
                post(() -> {
                    if (code == PICK_CA && manualCertificate != null) {
                        manualCertificate.setError("读取失败，请选择房主提供的公开 CA 文件。");
                    } else {
                        show(code == PICK_ACCOUNT ? serverInfo : lobbyNotice, "读取文件失败。请核对文件类型及大小后重试。", FAIL);
                    }
                });
            } finally {
                post(() -> setWorking(false));
            }
        });
    }

    private void refreshServers(int selected) {
        setWorking(true);
        show(serverInfo, "正在检测账号服务器…", MUTED);
        worker.execute(() -> {
            if (selected >= 0) {
                JSONObject result = request("select_profile", selected);
                post(() -> applyImport(PICK_ACCOUNT, result));
                if (!passed(result)) {
                    post(() -> setWorking(false));
                    return;
                }
            }
            detectServer();
            post(() -> setWorking(false));
        });
    }

    private void detectServer() {
        JSONObject reply = request("profiles");
        JSONArray entries = reply.optJSONArray("servers");
        if (!passed(reply) || entries == null || entries.length() == 0) {
            post(() -> {
                servers = new String[0];
                profileReady = false;
                show(serverInfo, passed(reply) ? "未保存服务器" : message(reply), passed(reply) ? MUTED : FAIL);
            });
            return;
        }
        String[] addresses = new String[entries.length()];
        for (int i = 0; i < addresses.length; i++) addresses[i] = entries.optString(i);
        post(() -> {
            servers = addresses;
            profileReady = true;
            if (!signedIn) show(accountInfo, "请登录或注册账号。", MUTED);
            show(serverInfo, addresses[0] + " · 正在检测…", MUTED);
        });
        JSONObject status = request("check_server");
        post(() -> show(serverInfo, addresses[0] + " · " + (passed(status) ? "可连接" : message(status)),
                passed(status) ? GOOD : FAIL));
    }

    private void clearAccount() {
        signedIn = invitationReady = guestReconnect = guestReconnectReady = false;
        if (!hostActive) resetRequired = false;
        password.setText("");
        username.setText("");
        roomCode.setText("");
        show(accountInfo, "请登录或注册账号。", MUTED);
        show(inviteInfo, "口令由房主生成，双方需使用同一台账号服务器。", MUTED);
    }

    private void signOut() {
        setWorking(true);
        worker.execute(() -> {
            JSONObject reply = request("logout");
            post(() -> {
                if (passed(reply)) {
                    clearAccount();
                    show(lobbyNotice, "", MUTED);
                } else {
                    show(accountInfo, message(reply), FAIL);
                }
                setWorking(false);
            });
        });
    }

    private void showManualInvite() {
        LinearLayout fields = column(18);
        EditText host = field("房主的局域网 IPv4", InputType.TYPE_CLASS_TEXT);
        EditText port = field("房间基准端口", InputType.TYPE_CLASS_NUMBER);
        port.setText(String.valueOf(DEFAULT_ROOM_PORT));
        add(fields, host, 0);
        add(fields, port, 6);
        Spinner seat = choice(fields, "分配给你的座位", SEATS, 1);
        EditText credential = field("座位凭据", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        add(fields, credential, 6);
        EditText pem = field("粘贴房间公开 CA 证书（PEM）", InputType.TYPE_CLASS_TEXT
                | InputType.TYPE_TEXT_FLAG_MULTI_LINE | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        manualCertificate = pem;
        pem.setSingleLine(false);
        pem.setMaxLines(3);
        add(fields, pem, 6);
        Button select = button("选择房间公开 CA 文件", false);
        select.setOnClickListener(view -> pick(PICK_CA));
        add(fields, select, 6);
        TextView error = label("", 14, FAIL, false);
        add(fields, error, 4);
        ScrollView scroll = new ScrollView(this);
        scroll.addView(fields);
        AlertDialog dialog = new AlertDialog.Builder(this).setTitle("手动输入房间信息")
                .setView(scroll).setPositiveButton("确认", null).setNegativeButton("取消", null).create();
        dialog.setOnDismissListener(d -> manualCertificate = null);
        dialog.show();
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(view -> {
            if (working) return;
            int base;
            try {
                base = Integer.parseInt(port.getText().toString().trim());
            } catch (NumberFormatException invalid) {
                port.setError("请输入房间基准端口");
                return;
            }
            String ip = host.getText().toString().trim();
            String seatName = SEATS[seat.getSelectedItemPosition()];
            String key = credential.getText().toString().trim();
            String ca = pem.getText().toString().trim();
            setWorking(true);
            worker.execute(() -> {
                JSONObject reply = request("manual_invite", ip, base, seatName, key, ca);
                post(() -> {
                    if (passed(reply)) {
                        dialog.dismiss();
                        applyImport(PICK_INVITE, reply);
                    } else {
                        show(error, message(reply), FAIL);
                    }
                    setWorking(false);
                });
            });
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

    private void issueInviteCode() {
        if (!hosting || !hostInviteReady || !codeAvailable || codePending || recovering || leaving || working) return;
        long generation = roomViewGeneration;
        codeRequested = codePending = true;
        invitationCode = codeError = "";
        notice = "";
        updateButtons();
        worker.execute(() -> {
            JSONObject reply = request("issue_code");
            post(() -> {
                if (generation != roomViewGeneration || passed(reply)) return;
                codePending = false;
                notice = message(reply);
                updateButtons();
            });
        });
    }

    private void copyInviteCode() {
        if (invitationCode.isEmpty() || !codeAvailable || codePending) return;
        ClipData clip = ClipData.newPlainText("房间邀请口令", invitationCode);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N) {
            PersistableBundle flags = new PersistableBundle();
            flags.putBoolean("android.content.extra.IS_SENSITIVE", true);
            clip.getDescription().setExtras(flags);
        }
        try {
            getSystemService(ClipboardManager.class).setPrimaryClip(clip);
            notice = "已复制口令，请只发给队友。";
        } catch (SecurityException error) {
            notice = "无法复制，请直接告诉队友六位口令。";
        }
    }

    private void applyImport(int code, JSONObject result) {
        if (!passed(result)) {
            show(code == PICK_ACCOUNT ? serverInfo : lobbyNotice, message(result), FAIL);
            return;
        }
        if (code == PICK_ACCOUNT) {
            profileReady = true;
            if (result.optBoolean("changed")) clearAccount();
        } else {
            invitationReady = true;
            guestReconnect = result.optBoolean("guest_reconnect");
            resetRequired = result.optBoolean("reset_required");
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
                    accountName = reply.optString("username");
                    show(accountInfo, "已登录 " + accountName, GOOD);
                    if (servers.length > 0) show(serverInfo, servers[0] + " · 可连接", GOOD);
                    debug("login=PASS");
                } else {
                    show(accountInfo, message(reply), FAIL);
                    debug("login=FAIL");
                }
                setWorking(false);
                if (signedIn && onlineHistoryPending && lobby.getVisibility() == View.VISIBLE) openRecords(true);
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
                    if ("join_code".equals(action)) {
                        invitationReady = true;
                        roomCode.setText("");
                        show(inviteInfo, "已获取房间信息，可返回本局。", GOOD);
                    }
                    roomLocalAddresses = local;
                    lanAvailable = true;
                    showDriving(ownsRoom, creating);
                    refreshLanAvailability();
                } else {
                    updateHostState(state);
                    if (result.optBoolean("login_expired")) {
                        signedIn = false;
                        show(accountInfo, message(result), FAIL);
                    } else if ("join_code".equals(action)) {
                        roomCode.setError(message(result));
                    }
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
        if (creating) codeRequested = false;
        codePending = codeAvailable = false;
        invitationCode = codeError = "";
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
        dropPane();
        driveNotice.setVisibility(View.VISIBLE);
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
        SeatCommand sample = mayDrive() ? input : SeatCommand.BRAKE;
        boolean needsRoad = tracking && !roadShown;
        worker.execute(() -> {
            if (tracking && lanAvailable) request("input", sample.throttle, sample.brake,
                    sample.steering, sample.reverse, sample.limit, sample.gear);
            JSONObject state = request("state");
            JSONObject road = needsRoad && state.optJSONObject("view") != null ? roadData() : null;
            post(() -> {
                reading = false;
                if (generation == roomViewGeneration) {
                    if (tracking) {
                        if (road != null) {
                            installPane(state.optString("seat","A"), road);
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
            if (pane != null) pane.setState(state);
            if (!wasRecovering && driveMenu != null) driveMenu.dismiss();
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
            driveNotice.setVisibility(View.VISIBLE);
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
        if (pane != null) pane.setState(state);
        String seat = state.optString("seat");
        JSONObject world = object(view, "state");
        JSONObject car = object(object(world, "vehicles"), seat);
        JSONObject controls = object(view, "controls");
        JSONObject mine = object(controls, seat);
        boolean receiving = mine.optBoolean("receiving");
        JSONObject peer = object(controls, "A".equals(seat) ? "B" : "A");
        JSONObject result = world.optJSONObject("result");
        joined = "joined".equals(status);
        if (hosting && receiving && codeAvailable && !codeRequested) issueInviteCode();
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
        String current = state.optString("feedback");
        if (!current.isEmpty()) {
            notice = current;
            noticeUntil = android.os.SystemClock.uptimeMillis() + 2400;
        } else if (started && android.os.SystemClock.uptimeMillis() > noticeUntil) notice = "";
        String guidance;
        if (leaving) {
            guidance = "正在退出房间，等待房主确认。";
        } else if (result != null) {
            guidance = String.format(Locale.ROOT, "%s · 用时 %.1f 秒",
                    result.optBoolean("succeeded") ? "运输完成" : "运输未完成", result.optDouble("elapsed_s", 0.0));
            if (!settledLogged) {
                settledLogged = true;
                debug("room=SETTLED");
                if (driveMenu != null) driveMenu.dismiss();
                driveMenu = TripRecords.result(this, result, "局域网联机   ·   " + seat + " 车",
                        state.optString("archive_warning", "请在我的联机记录中查看归档结果。"), this::exitRoom, null);
            }
        } else if (takingSeat) {
            guidance = "本车正在由 AI 停稳，等待交还驾驶权。";
        } else if (!receiving && !started && !paused) {
            guidance = "正在核对本车驾驶权限。";
        } else if (!started && hosting && codeAvailable) {
            guidance = "口令有效 10 分钟，刷新后旧口令失效。";
        } else {
            guidance = "";
        }
        String archiveWarning = state.optString("archive_warning");
        if (codeAvailable && !codeError.isEmpty()) {
            guidance = codeError + " 可重试或导出房间邀请。";
            notice = "";
        }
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
                        showLobby(signedIn ? "本局已保留。若要主动退席，请重连后从菜单确认离开。" : "请重新登录原账号。", false);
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
        dropPane();
        driving.setVisibility(View.GONE);
        lobby.setVisibility(View.VISIBLE);
        getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        show(lobbyNotice, detail, failure ? FAIL : MUTED);
        updateButtons();
    }

    private void queuePoll() {
        handler.removeCallbacks(pollTask);
        if (resumed && !destroyed && (roomTracked || hostActive || guestReconnect)) {
            handler.postDelayed(pollTask, roomTracked ? home.interval() : HOST_LOBBY_POLL_MS);
        }
    }

    private boolean mayDrive() {
        return roomTracked && canDrive && lanAvailable && resumed && hasWindowFocus()
                && !leaving && !working && (driveMenu == null || !driveMenu.isShowing());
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

    private void clearTouches() {
        if (pane != null) pane.releaseInputs();
        input = SeatCommand.BRAKE;
    }

    private void dropPane() {
        if (driveMenu != null) driveMenu.dismiss();
        driveMenu = null;
        if (pane != null) roadSpace.removeView(pane);
        pane = null;
        input = SeatCommand.BRAKE;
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
        if (offline != null) offline.background(false);
        refreshLanAvailability();
        queuePoll();
        updateButtons();
    }

    @Override
    protected void onPause() {
        resumed = false;
        if (offline != null) offline.background(true);
        handler.removeCallbacks(pollTask);
        suspendInput();
        super.onPause();
    }

    @Override
    public void onWindowFocusChanged(boolean focus) {
        super.onWindowFocusChanged(focus);
        if (home == null || destroyed) return;
        if (focus) updateButtons();
        else suspendInput();
    }

    @Override
    public void onBackPressed() {
        if (offline != null) offline.back();
        else if (roomTracked) networkMenu();
        else if (lobby.getVisibility() == View.VISIBLE || records != null) mainMenu();
        else if (!home.back()) confirmExit();
    }

    @Override
    protected void onDestroy() {
        destroyed = true;
        if (offline != null) offline.close();
        dropPane();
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
            ensurePython();
            guest = Python.getInstance().getModule("guest")
                    .callAttr("GuestSession", getCacheDir().getAbsolutePath(), getFilesDir().getAbsolutePath());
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
        codeAvailable = state.optBoolean("offer_code");
        codePending = state.optBoolean("code_pending");
        invitationCode = state.optString("invite_code");
        codeError = state.optString("code_error");
        hostReconnect = state.optBoolean("host_reconnect");
        guestReconnect = state.optBoolean("guest_reconnect");
        guestReconnectReady = state.optBoolean("guest_reconnect_ready");
        resetRequired = state.optBoolean("reset_required");
    }

    private void updateButtons() {
        home.account(signedIn ? accountName : null);
        lobbyTitle.setText(accountOnly ? "   联机账号" : signedIn ? "   局域网联机" : "   局域网登录");
        hostCard.setVisibility(signedIn && !accountOnly ? View.VISIBLE : View.GONE);
        joinCard.setVisibility(signedIn && !accountOnly && !hostActive ? View.VISIBLE : View.GONE);
        boolean editable = !working && !hostActive && !roomTracked;
        importAccount.setEnabled(editable);
        switchServer.setEnabled(editable && servers.length > 1);
        refreshServer.setEnabled(!working && !roomTracked && profileReady);
        logout.setVisibility(signedIn ? View.VISIBLE : View.GONE);
        logout.setEnabled(!working && !roomTracked);
        loginForm.setVisibility(signedIn ? View.GONE : View.VISIBLE);
        importInvite.setEnabled(editable && signedIn);
        manualInvite.setEnabled(editable && signedIn);
        roomCode.setEnabled(editable && signedIn);
        joinByCode.setEnabled(editable && signedIn && lanAvailable);
        login.setEnabled(profileReady && !working);
        register.setEnabled(profileReady && !working);
        join.setText(guestReconnect ? "重连本局" : "加入房间");
        boolean canJoin = signedIn && invitationReady && !working && !hostActive && lanAvailable
                && (!guestReconnect || guestReconnectReady);
        boolean needsGuestReset = guestReconnect && resetRequired;
        join.setVisibility(needsGuestReset || !invitationReady ? View.GONE : View.VISIBLE);
        join.setEnabled(canJoin && !needsGuestReset);
        resetGuest.setVisibility(needsGuestReset ? View.VISIBLE : View.GONE);
        resetGuest.setEnabled(canJoin && needsGuestReset);
        createRoom.setEnabled(signedIn && !working && !hostActive && lanAvailable);
        createRoom.setVisibility(hostActive ? View.GONE : View.VISIBLE);
        String status = hostClosing ? "正在关闭自建房间。"
                : hostActive && !lanAvailable ? "房间已暂停，请恢复建房时使用的局域网地址。"
                : hostActive && !hostInviteReady && !roomTracked ? "自建房间已保留，请用建房时的账号返回。"
                : hostReconnect && hostReturnable ? "房间已保留，请手动重连本局。"
                : hostActive ? "这台设备的房间还在运行。"
                : signedIn ? "选好路线和座位后，可复制口令或导出邀请。" : "登录后可创建或加入房间。";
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
        inviteBar.setVisibility(hosting && !recovering && (codeAvailable || !canDrive && !settledLogged) ? View.VISIBLE : View.GONE);
        boolean offer = hosting && codeAvailable && hostInviteReady;
        copyCode.setVisibility(offer ? View.VISIBLE : View.GONE);
        refreshCode.setVisibility(offer ? View.VISIBLE : View.GONE);
        String caption = codePending ? "正在生成…" : invitationCode.isEmpty() ? "暂无口令" : invitationCode + " · 复制";
        if (!caption.contentEquals(copyCode.getText())) copyCode.setText(caption);
        boolean readyToIssue = offer && !codePending && !working && !leaving && lanAvailable;
        copyCode.setEnabled(readyToIssue && !invitationCode.isEmpty());
        refreshCode.setEnabled(readyToIssue);
        exportInvite.setEnabled(hostInviteReady && !leaving && !working && !recovering);
        if (pane != null) pane.setDrivingEnabled(mayDrive());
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

    private void show(TextView view, String text, int color) {
        if (view == driveNotice) view.setVisibility(text.trim().isEmpty() ? View.GONE : View.VISIBLE);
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
