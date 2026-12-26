package org.rover.tianmen.preflight;

import android.app.Activity;
import android.app.AlertDialog;
import android.graphics.Typeface;
import android.graphics.drawable.ColorDrawable;
import android.graphics.drawable.GradientDrawable;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.text.ParseException;
import java.text.SimpleDateFormat;
import java.util.Locale;
import java.util.TimeZone;

/** Local scores and signed-in room history share the same two-seat detail view. */
public final class TripRecords {
    private static final int PAPER = 0xff122326, CARD = 0xff203739, TEXT = 0xfff2f7f5;
    private static final int DIM = 0xffb3c8c6, MINT = 0xff83d8ca, GOLD = 0xffffc263, RED = 0xffff9f8f;
    private static final int MATCH = ViewGroup.LayoutParams.MATCH_PARENT;
    private static final int WRAP = ViewGroup.LayoutParams.WRAP_CONTENT;
    private final Activity activity;
    private final float density;

    private TripRecords(Activity activity) {
        this.activity = activity;
        density = activity.getResources().getDisplayMetrics().density;
    }

    public static AlertDialog result(Activity activity, JSONObject result, String subtitle,
                                     String storage, Runnable onReturn, Runnable retry) {
        return new TripRecords(activity).details(result, subtitle, storage, onReturn, retry);
    }

    public static View records(Activity activity, boolean online, JSONArray records,
                               Runnable back, Runnable switchTab, Runnable exportCSV) {
        return new TripRecords(activity).history(online, records, back, switchTab, exportCSV);
    }

    private AlertDialog details(JSONObject result, String subtitle, String storage,
                                Runnable onReturn, Runnable retry) {
        boolean success = result.optBoolean("succeeded");
        ScrollView scroll = new ScrollView(activity);
        LinearLayout body = column(18);
        body.setBackground(shape(PAPER));
        scroll.addView(body);
        add(body, label(success ? "运输完成" : "运输失败", 24, success ? TEXT : RED, true), 0);
        if (subtitle != null && !subtitle.isEmpty()) add(body, label(subtitle, 14, DIM, false), 5);
        if (!success) {
            String reason = switch (result.optString("reason")) {
                case "both_left" -> "两名驾驶员均已退席";
                case "damage" -> "车辆耐久耗尽";
                case "collision" -> "车辆发生碰撞";
                default -> "";
            };
            if (!result.isNull("falling_truck")) reason = result.optString("falling_truck") + " 车坠崖";
            if (!reason.isEmpty()) add(body, label(reason, 14, RED, false), 5);
        }
        LinearLayout totals = row();
        equal(totals, label(result.optString("route_label", "运输"), 16, GOLD, true));
        equal(totals, label("本轮用时\n" + seconds(result.optDouble("elapsed_s")), 14, TEXT, false));
        equal(totals, label("会车停等\n" + seconds(result.optDouble("bay_wait_s")), 14, TEXT, false));
        add(body, totals, 14);
        LinearLayout cards = row();
        equal(cards, seatCard(result, "A"));
        equal(cards, seatCard(result, "B"));
        add(body, cards, 12);
        if (storage != null && !storage.isEmpty()) add(body, label(storage, 13, DIM, false), 10);
        AlertDialog dialog = new AlertDialog.Builder(activity).setView(scroll).create();
        dialog.setCancelable(onReturn == null);
        LinearLayout actions = row();
        String exit = onReturn == null ? "返回记录" : retry == null ? "退出房间" : "返回主菜单";
        equal(actions, action(exit, retry == null, () -> {
            dialog.dismiss();
            if (onReturn != null) onReturn.run();
        }));
        if (retry != null) equal(actions, action("重新开始", true, () -> {
            dialog.dismiss();
            retry.run();
        }));
        add(body, actions, 14);
        dialog.show();
        if (dialog.getWindow() != null) {
            dialog.getWindow().setBackgroundDrawable(new ColorDrawable(0));
            int screen = activity.getResources().getDisplayMetrics().widthPixels;
            dialog.getWindow().setLayout(Math.min(dp(590), screen - dp(26)), WRAP);
        }
        return dialog;
    }

    private View seatCard(JSONObject result, String seat) {
        String name = seat.toLowerCase(Locale.ROOT);
        boolean done = result.optBoolean(name + "_serviced", result.optInt(name + "_cargo") == 1);
        int contacts = result.optInt(name + "_collisions", -1);
        double health = result.optDouble(name + "_health");
        JSONArray vehicles = result.optJSONArray("vehicles");
        for (int i = 0; vehicles != null && i < vehicles.length(); i++) {
            JSONObject car = vehicles.optJSONObject(i);
            if (car != null && seat.equals(car.optString("truck_id"))) {
                done = car.optBoolean("cargo_serviced");
                contacts = car.optInt("collision_count", -1);
                health = car.optDouble("health");
                break;
            }
        }
        LinearLayout card = column(11);
        card.setBackground(shape(CARD));
        add(card, label(seat + " 车", 18, "A".equals(seat) ? GOLD : MINT, true), 0);
        String job = "A".equals(seat) ? "卸货" : "装货";
        add(card, label(job + (done ? "已完成" : "未完成"), 14, done ? MINT : DIM, false), 6);
        add(card, label("碰撞  " + (contacts < 0 ? "—" : contacts + " 次"), 14, TEXT, false), 4);
        String value = Double.isFinite(health) ? String.format(Locale.ROOT, "%.1f%%", health) : "—";
        add(card, label("耐久  " + value, 14, health < 25 ? RED : TEXT, false), 4);
        return card;
    }

    private View history(boolean online, JSONArray records, Runnable back, Runnable switchTab, Runnable export) {
        ScrollView scroll = new ScrollView(activity);
        scroll.setFillViewport(true);
        scroll.setBackgroundColor(PAPER);
        LinearLayout body = column(16);
        scroll.addView(body);
        LinearLayout title = row();
        title.addView(action("← 返回主菜单", false, back));
        TextView heading = label("运输记录", 23, TEXT, true);
        heading.setPadding(dp(18), 0, 0, 0);
        title.addView(heading, new LinearLayout.LayoutParams(0, WRAP, 1));
        if (!online && export != null && records != null && records.length() > 0) {
            title.addView(action("本机导出 CSV", false, export));
        }
        add(body, title, 0);
        LinearLayout tabs = row();
        equal(tabs, action("本机记录", !online, online ? switchTab : null));
        equal(tabs, action("我的联机记录", online, online ? null : switchTab));
        add(body, tabs, 14);
        if (records == null || records.length() == 0) {
            String hint = online ? "当前账号暂无联机记录" : "完成单人运输或同机双人后，可在这里查看结算";
            add(body, label(hint, 16, DIM, false), 32);
        } else {
            String hint = online ? "当前账号参与的房间" : "本机的单人运输和同机双人";
            add(body, label(hint + "   ·   " + records.length() + " 局   ·   点选查看详情", 13, DIM, false), 12);
            append(body, records, online, 0);
        }
        return scroll;
    }

    private void append(LinearLayout body, JSONArray rows, boolean online, int start) {
        int end = Math.min(rows.length(), start + 20);
        for (int i = start; i < end; i++) {
            JSONObject row = rows.optJSONObject(i);
            if (row == null) continue;
            JSONObject result = online ? row.optJSONObject("result") : row;
            String date = "";
            for (String key : new String[]{"ended_at", "finished_at", "closed_at", "created_at"}) {
                if (!row.isNull(key)) {
                    date = localTime(row.optString(key));
                    break;
                }
            }
            String route = online ? routeName(row.optString("route")) : row.optString("route_label");
            String difficulty = switch (row.optString("difficulty")) {
                case "easy" -> "简单";
                case "normal" -> "普通";
                case "hard" -> "困难";
                default -> "";
            };
            String people;
            JSONObject members = row.optJSONObject("members");
            if (online) {
                people = members == null ? "局域网联机" : "A 车 " + members.optString("A", "待加入")
                        + "    B 车 " + members.optString("B", "待加入");
            } else {
                people = "ai".equals(row.optString("a_driver")) ? "你驾驶 B 车 · AI 驾驶 A 车"
                        : "ai".equals(row.optString("b_driver")) ? "你驾驶 A 车 · AI 驾驶 B 车" : "同机双人";
            }
            String subtitle = date + "  ·  " + difficulty + "难度";
            String progress = result == null ? pending(row.optString("status"))
                    : result.optBoolean("succeeded") ? "完成" : "失败";
            String time = result == null ? "" : "   " + seconds(result.optDouble("elapsed_s"));
            LinearLayout line = row();
            line.setPadding(dp(12), dp(9), dp(12), dp(9));
            line.setBackground(shape(CARD));
            line.addView(label(route + "    " + progress + time + "\n" + subtitle, 14, TEXT, false),
                    new LinearLayout.LayoutParams(0, WRAP, 1.45f));
            line.addView(label(people, 13, DIM, false), new LinearLayout.LayoutParams(0, WRAP, 1f));
            line.addView(label("   ›", 20, GOLD, true));
            String detail = subtitle + "\n" + people;
            line.setOnClickListener(v -> {
                if (result != null) details(result, detail, "", null, null);
                else new AlertDialog.Builder(activity).setTitle(route + " · " + progress)
                        .setMessage(detail + "\n\n此房间暂无结算。")
                        .setPositiveButton("返回记录", null).show();
            });
            add(body, line, 7);
        }
        if (end < rows.length()) {
            Button more = action("显示更多", false, null);
            more.setOnClickListener(v -> {
                body.removeView(more);
                append(body, rows, online, end);
            });
            add(body, more, 10);
        }
    }

    static String routeName(String key) {
        return switch (key) {
            case "short" -> "短途";
            case "medium" -> "中途";
            case "long" -> "长途";
            default -> "运输";
        };
    }

    static String pending(String status) {
        return switch (status) {
            case "aborted" -> "已中止";
            case "running" -> "运输中";
            case "finished" -> "待同步";
            default -> "等待中";
        };
    }

    static String localTime(String utc) {
        if (utc.length() < 19) return "—";
        SimpleDateFormat source = new SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss", Locale.ROOT);
        source.setTimeZone(TimeZone.getTimeZone("UTC"));
        source.setLenient(false);
        try {
            return new SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.ROOT)
                    .format(source.parse(utc.substring(0, 19)));
        } catch (ParseException ignored) {
            return "—";
        }
    }

    static String seconds(double value) {
        return Double.isFinite(value) ? String.format(Locale.ROOT, "%.1f 秒", value) : "—";
    }

    private int dp(int value) { return Math.round(value * density); }

    private LinearLayout column(int padding) {
        LinearLayout panel = new LinearLayout(activity);
        panel.setOrientation(LinearLayout.VERTICAL);
        int inset = dp(padding);
        panel.setPadding(inset, inset, inset, inset);
        return panel;
    }

    private LinearLayout row() {
        LinearLayout panel = new LinearLayout(activity);
        panel.setOrientation(LinearLayout.HORIZONTAL);
        panel.setGravity(Gravity.CENTER_VERTICAL);
        return panel;
    }

    private void equal(LinearLayout row, View child) {
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(0, WRAP, 1);
        if (row.getChildCount() > 0) params.leftMargin = dp(8);
        row.addView(child, params);
    }

    private void add(LinearLayout column, View child, int gap) {
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(MATCH, WRAP);
        params.topMargin = dp(gap);
        column.addView(child, params);
    }

    private TextView label(String text, int size, int color, boolean bold) {
        TextView label = new TextView(activity);
        label.setText(text);
        label.setTextSize(size);
        label.setTextColor(color);
        if (bold) label.setTypeface(Typeface.DEFAULT_BOLD);
        return label;
    }

    private Button action(String text, boolean primary, Runnable click) {
        Button button = new Button(activity);
        button.setText(text);
        button.setTextSize(14);
        button.setAllCaps(false);
        button.setTextColor(primary ? PAPER : TEXT);
        button.setBackground(shape(primary ? GOLD : CARD));
        button.setMinHeight(dp(44));
        button.setPadding(dp(12), dp(6), dp(12), dp(6));
        if (click != null) button.setOnClickListener(v -> click.run());
        return button;
    }

    private GradientDrawable shape(int color) {
        GradientDrawable shape = new GradientDrawable();
        shape.setCornerRadius(dp(8));
        shape.setColor(color);
        return shape;
    }
}
