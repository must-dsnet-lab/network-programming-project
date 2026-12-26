package org.rover.tianmen.preflight;

/** Per-seat instructions. Only the shared simulation can assign a truck to the bay. */
final class DriveGuidance {
    private static final double APPROACH_M = 45; // PySide6 _delivery_guidance
    private final String seat, other;
    private final boolean up;
    String phase = "", assigned = "", falling = "";
    double bayStart, bayEnd, station;
    float speed;
    int limit;
    boolean ready, parked, serviced, finished, succeeded, waitingForPeer, locked, paused;
    boolean warning, positive;
    boolean online, offline, started, connected, left, ai, fault, peerParked, peerServiced;
    double peerSpeed;
    boolean peerWarning;
    private boolean seenPeer;

    DriveGuidance(String seat) {
        this.seat = seat;
        up = "A".equals(seat);
        other = up ? "B" : "A";
    }

    private String warn(String text) {
        warning = true;
        return text;
    }

    /** Match _update_room_status and DeliveryTask. Stale parking data must not hide a link loss. */
    String partner() {
        peerWarning = false;
        if (offline) return "暂无数据";
        seenPeer |= connected;
        String label = other + " 车";
        if (online && !finished && !ai) {
            if (left) return label + "已退出";
            if (!connected) {
                peerWarning = seenPeer || started;
                return label + (peerWarning ? "已断线" : "未入场");
            }
            if (fault) {
                peerWarning = true;
                return label + "控制中断";
            }
        }
        if (ai && !finished) label += " AI 驾驶";
        else if (peerServiced) return label + (up ? "已装货" : "已卸货");
        else label += peerParked ? "已驻车" : peerSpeed > 0 ? "行驶中" : "已停稳";
        if (finished || locked || paused || waitingForPeer || serviced || peerServiced) return label;
        return label + switch (phase) {
            case "waiting" -> " · 待会车";
            case "ready_to_pass" -> " · 准备会车";
            case "passing" -> " · 会车中";
            case "ready_to_merge" -> seat.equals(assigned) ? " · 已通过" :
                    other.equals(assigned) ? " · 可并线" : "";
            case "complete" -> " · 会车完成";
            case "aborted" -> " · 会车中断";
            default -> "";
        };
    }

    String text() {
        warning = positive = false;
        if (finished) {
            positive = succeeded;
            return succeeded ? "运输完成" : warn("运输失败");
        }
        if (offline) return warn(locked ? "本车已保护停车" : "本车已断线");
        if (!falling.isEmpty()) return warn(falling + " 车正在坠落");
        if (locked) return warn("本车已保护停车");
        if (paused) return "运输已暂停";
        if (waitingForPeer) return "等待队友就绪";
        if (serviced) {
            positive = true;
            return "本车已完成，等 " + other + " 车";
        }
        if (ready) {
            if (speed > 0) return "整车进站，请停稳";
            if (!parked) return "请驻车";
            return up ? "请卸货" : "请装货";
        }

        double distance = up ? bayStart - station : station - bayEnd;
        boolean near = bayEnd > bayStart && distance <= APPROACH_M && distance >= bayStart - bayEnd;
        boolean mine = seat.equals(assigned);
        // 'waiting' already applies at both departure stations, initially with no yielding seat.
        if ("waiting".equals(phase) && near) {
            if (mine) return warn(parked ? "调整车位，整车入湾" : "本车入湾，停稳后驻车");
            if (other.equals(assigned)) return warn("湾前等 " + other + " 车入湾");
            return "接近会车湾 · 先到先入";
        }
        if ("passing".equals(phase) || "ready_to_pass".equals(phase)) {
            if (mine) return "湾内等 " + other + " 车通过";
            if (near && other.equals(assigned)) return parked ? "解除驻车后通过" : "沿主路低速通过";
        }
        if ("ready_to_merge".equals(phase) && mine) {
            positive = true;
            return parked ? "解除驻车后出湾" : "低速并线";
        }
        if (parked) return "点解除驻车";
        if (limit == 0) return "点限速升档";
        if ("waiting".equals(phase) && bayEnd > bayStart && distance > APPROACH_M) {
            return "会车湾 " + (int) Math.ceil(distance) + " m";
        }
        return up ? "上山 · 工程站卸货" : "下山 · 出发站装货";
    }
}
