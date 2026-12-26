#include "TianmenDeliveryMenu.h"

#include "TianmenCabDisplays.h"
#include "TianmenDeliveryLink.h"

bool FTianmenDeliveryMenu::CanOfferRecovery(const FTianmenDeliveryFrame& Frame) const
{
    return bOnline && Frame.LinkLost() && (Frame.CanRetry() || Frame.Status == TEXT("reset_required"));
}

void FTianmenDeliveryMenu::Show(EPage Next)
{
    bFromRecovery = Page == EPage::Recovery && Next == EPage::Leave;
    Page = Next;
    Selected = 0;
    if (Next == EPage::Settings)
    {
        DraftQuality = Quality;
        DraftVolume = Volume;
        Selected = FMath::Clamp(Quality - 1, 0, 2);
    }
}

void FTianmenDeliveryMenu::Back()
{
    if (bFromRecovery) { Show(EPage::Recovery); return; }
    const EPage From = Page;
    Show(Page == EPage::Main ? EPage::Hidden : EPage::Main);
    if (From == EPage::Room || From == EPage::Restart) { Selected = 1; }
    if (From == EPage::Keys) { Selected = 2; }
    if (From == EPage::Settings) { Selected = 3; }
    if (From == EPage::Leave) { Selected = 4; }
}

void FTianmenDeliveryMenu::Move(int32 Step, bool bHorizontal)
{
    if (!IsOpen()) { return; }
    if (Page != EPage::Settings)
    {
        Selected = (Selected + Count() + Step) % Count();
        return;
    }
    // Three rows: quality presets, volume controls, cancel/apply.
    const int32 Row = Selected < 3 ? 0 : Selected < 5 ? 1 : 2;
    if (bHorizontal)
    {
        const int32 First = Row == 0 ? 0 : Row == 1 ? 3 : 5;
        const int32 Length = Row == 0 ? 3 : 2;
        Selected = First + (Selected - First + Length + Step) % Length;
    }
    else
    {
        const int32 Next = (Row + 3 + Step) % 3;
        const bool bRight = Selected == 2 || Selected == 4 || Selected == 6;
        Selected = Next == 0 ? FMath::Clamp(DraftQuality - 1, 0, 2) : (Next == 1 ? 3 : 5) + int32(bRight);
    }
}

FTianmenDeliveryMenu::EChoice FTianmenDeliveryMenu::Activate()
{
    if (Selected < 0 || Selected >= Count()) { return EChoice::None; }
    if (Page == EPage::Recovery)
    {
        if (Selected == 0) { return EChoice::RecoverLink; }
        Show(EPage::Leave);
        return EChoice::None;
    }
    if (Page == EPage::Main)
    {
        if (Selected == 0) { return EChoice::Resume; }
        if (Selected == 1) { Show(bOnline ? EPage::Room : EPage::Restart); }
        else if (Selected == 2) { Show(EPage::Keys); }
        else if (Selected == 3) { Show(EPage::Settings); }
        else { Show(EPage::Leave); }
    }
    else if (Page == EPage::Settings)
    {
        if (Selected < 3) { DraftQuality = Selected + 1; }
        else if (Selected < 5) { DraftVolume = FMath::Clamp(DraftVolume + (Selected == 3 ? -5 : 5), 0, 100); }
        else if (Selected == 5) { Back(); }
        else { return EChoice::Apply; }
    }
    else if (IsConfirmation() && Selected == 1)
    {
        return Page == EPage::Restart ? EChoice::Restart : EChoice::Leave;
    }
    else { Back(); }
    return EChoice::None;
}

FTianmenDeliveryMenu::FPanel FTianmenDeliveryMenu::Layout(FVector2D Size)
{
    // Keep the left edge at 4.55% as in the launcher. Leave enough height
    // for the full key guide and footer even in the smaller local windows.
    const double Scale = FMath::Min3(FMath::Max(1.0, Size.X / 1280.0), Size.X * .90 / Width, Size.Y / 566.0);
    return {Size.X * .0455, Size.Y * .054, Scale};
}

FTianmenDeliveryMenu::FButton FTianmenDeliveryMenu::Button(int32 Index) const
{
    if (Page == EPage::Main) { return {0, 132 + 57.0 * Index, Column, 48}; }
    if (Page == EPage::Settings)
    {
        if (Index < 3) { return {20 + Index * 130.0, 188, 122, 43}; }
        if (Index < 5) { return {20 + (Index - 3) * 330.0, 295, 52, 42}; }
        return {(Index - 5) * 217.0, 367, 207, 48};
    }
    if (IsConfirmation()) { return {0, 154 + Index * 59.0, Column, 49}; }
    if (Page == EPage::Recovery) { return {0, 250 + Index * 59.0, Column, 49}; }
    return {0, Page == EPage::Keys ? 404.0 : 314.0, 218, 44};
}

int32 FTianmenDeliveryMenu::Hit(FVector2D Size, FVector2D Mouse) const
{
    const auto P = Layout(Size);
    if (P.Scale <= 0) { return INDEX_NONE; }
    const double X = (Mouse.X - P.X) / P.Scale;
    const double Y = (Mouse.Y - P.Y) / P.Scale;
    for (int32 I = 0; I < Count(); ++I)
    {
        const auto B = Button(I);
        if (X >= B.X && X < B.X + B.W && Y >= B.Y && Y < B.Y + B.H) { return I; }
    }
    return INDEX_NONE;
}

void FTianmenDeliveryMenu::Hover(FVector2D Size, FVector2D Mouse)
{
    if (LastMouse == Mouse) { return; }
    LastMouse = Mouse;
    const int32 Over = Hit(Size, Mouse);
    if (Over != INDEX_NONE) { Selected = Over; }
}

void FTianmenDeliveryMenu::Draw(FVector2D Size, const FTianmenDeliveryFrame& Frame, bool bChinese,
    FLabel Label, FRect Rect) const
{
    const auto L = [bChinese](const TCHAR* Zh, const TCHAR* En) { return bChinese ? Zh : En; };
    const FPanel P = Layout(Size);
    const double S = P.Scale;
    if (S <= 0) { return; }
    const FLinearColor Base(.003f, .010f, .016f, .97f), Row(.009f, .030f, .043f, .96f), Ink(.93f, .96f, .95f);
    const FLinearColor Mint(.24f, .73f, .64f), Amber(1.f, .55f, .11f), Muted(.50f, .65f, .67f);
    const FLinearColor Rule(.049f, .106f, .123f), Cap(.019f, .060f, .072f);
    const auto Box = [&](double X, double Y, double W, double H, FLinearColor Color)
    {
        Rect(P.X + X*S, P.Y + Y*S, W*S, H*S, Color);
    };
    const auto Text = [&](const FString& Value, double X, double Y, double W, double Points, FLinearColor Color, bool Center = false)
    {
        Label(Value, P.X + X*S, P.Y + Y*S, W*S, Points*S, Color, Center);
    };
    if (bPeerMenu && !IsOpen())
    {
        Box(0, 0, Column, 52, Base);
        Text(L(TEXT("双窗已暂停，请在另一窗口继续驾驶"), TEXT("Paused. Resume from the other window.")),
            20, 26, Column - 40, 14, Amber);
        return;
    }
    if (!IsOpen()) { return; }
    Rect(0, 0, Size.X, Size.Y, FLinearColor(.002f,.008f,.013f,.73f));
    const auto Task = TianmenCabDisplays::DeliveryTask(Frame, bChinese);
    const TCHAR* Title = bOnline ? L(TEXT("联机驾驶"), TEXT("Online driving")) : L(TEXT("运输已暂停"), TEXT("Paused"));
    const TCHAR* Note = bDual ? L(TEXT("两扇窗口已同步暂停"), TEXT("Both local trucks and the clock are paused."))
        : L(TEXT("本车、AI 与计时已暂停"), TEXT("Both trucks and the timer are paused."));
    if (bOnline)
    {
        Note = Frame.InputBlocked() ? L(TEXT("本车控制受限，返回驾驶画面查看提示"), TEXT("Return to the cab to check your connection."))
            : Frame.Player().bParked ? L(TEXT("本车已驻车，队友可继续驾驶"), TEXT("Parked. Your teammate can still drive."))
            : L(TEXT("本车制动中，房间计时继续"), TEXT("Braking. The room clock continues."));
    }
    if (Page == EPage::Recovery)
    {
        Title = Frame.CanRetry() ? L(TEXT("房间连接已中断"), TEXT("Room disconnected"))
            : L(TEXT("本车已保护停车"), TEXT("Vehicle secured"));
        Note = Frame.CanRetry() ? L(TEXT("检查局域网连接后，重连本局。"), TEXT("Check your network, then reconnect."))
            : L(TEXT("确认复位本车后，再恢复本局驾驶。"), TEXT("Confirm reset to regain control."));
    }
    else if (Page == EPage::Restart)
    {
        Title = L(TEXT("重新开始运输？"), TEXT("Restart trip?"));
        Note = L(TEXT("两车将回到出发站，清除本局进度。"), TEXT("Reset both trucks and discard this trip."));
    }
    else if (Page == EPage::Leave)
    {
        Title = bOnline ? L(TEXT("暂时离开房间？"), TEXT("Leave your seat?")) : L(TEXT("结束本次运输？"), TEXT("End this trip?"));
        Note = bOnline ? L(TEXT("离席后由 AI 接管。双方主动离开将中止本局。"), TEXT("AI takes over. Both leaving ends the trip."))
            : L(TEXT("本局进度将丢失，不会记录为完成。"), TEXT("This unfinished trip will be discarded."));
    }
    else if (Page == EPage::Room)
    {
        Title = L(TEXT("房间信息"), TEXT("Room details"));
    }
    else if (Page == EPage::Keys)
    {
        Title = L(TEXT("按键说明"), TEXT("Controls"));
    }
    else if (Page == EPage::Settings)
    {
        Title = L(TEXT("游戏设置"), TEXT("Settings"));
        Note = L(TEXT("仅对当前驾驶窗口生效，默认设置可在大厅修改。"), TEXT("This window only. Change defaults in the lobby."));
    }
    Text(FString::Printf(TEXT("TIANMEN     /     %s     /     %02d:%02d"), Frame.bPlayerB ? TEXT("B") : TEXT("A"),
        int32(Frame.ElapsedS) / 60, int32(Frame.ElapsedS) % 60), 0, 12, Width, 10, Mint);
    Text(Title, 0, 55, Width, 21, Ink);
    Text(Note, 0, 97, Width, 12, bOnline && Frame.InputBlocked() ? Amber : Muted);
    const auto Details = [&](double X, int32 RowIndex, const TCHAR* Key, const FString& Value)
    {
        const double Y = (Page == EPage::Main ? 164 : 157) + RowIndex * 37;
        Box(X + 20, Y - 18, Column - 40, 1, Rule);
        Text(Key, X + 20, Y, 108, 11.5, Muted);
        Text(Value, X + 136, Y, Column - 156, 12, Ink);
    };
    if (Page == EPage::Main)
    {
        Box(Right, 132, Column, 276, Row);
        Text(L(TEXT("运输任务"), TEXT("Assignment")), Right + 20, 159, 205, 14, Amber);
        Text(Task.TripLabel, Right + 255, 159, 150, 11.5, Mint, true);
        const double Distance = Frame.bPlayerB ? Frame.Player().StationM - Frame.StartM : Frame.EndM - Frame.Player().StationM;
        Details(Right, 1, L(TEXT("本车"), TEXT("Truck")), Frame.bPlayerB ? L(TEXT("B 车 · 下山"), TEXT("B · Downhill"))
            : L(TEXT("A 车 · 上山"), TEXT("A · Uphill")));
        Details(Right, 2, L(TEXT("目的地"), TEXT("Destination")), Task.Destination);
        Details(Right, 3, L(TEXT("货物"), TEXT("Cargo")), Task.Cargo);
        Details(Right, 4, L(TEXT("剩余里程"), TEXT("Remaining")), FString::Printf(TEXT("%.0f %s"),
            Frame.Player().bServiced ? 0.0 : FMath::Max(0.0, Distance), L(TEXT("米"), TEXT("m"))));
        Details(Right, 5, L(TEXT("车辆耐久"), TEXT("Durability")), FString::Printf(TEXT("%.1f%%"), Frame.Player().Health));
        Details(Right, 6, L(TEXT("队友"), TEXT("Teammate")), Task.Teammate);
    }
    else if (Page == EPage::Recovery)
    {
        Box(0, 132, Column, 93, Row);
        const FString Seat = Frame.bPlayerB ? L(TEXT("B 车"), TEXT("B")) : L(TEXT("A 车"), TEXT("A"));
        Details(0, 0, L(TEXT("本车"), TEXT("Truck")), Seat + (Frame.CanRetry()
            ? L(TEXT(" · 等待重连"), TEXT(" / disconnected")) : L(TEXT(" · 等待复位"), TEXT(" / reset required"))));
        Details(0, 1, L(TEXT("队友"), TEXT("Teammate")), Task.Teammate);
    }
    else if (Page == EPage::Room)
    {
        Box(0, 132, Column, 163, Row);
        Details(0, 0, L(TEXT("运输路线"), TEXT("Route")), Task.TripLabel);
        Details(0, 1, L(TEXT("本车耐久"), TEXT("Your HP")), FString::Printf(TEXT("%.1f%%"), Frame.Player().Health));
        Details(0, 2, L(TEXT("队友"), TEXT("Teammate")), Task.Teammate);
        Details(0, 3, L(TEXT("队友耐久"), TEXT("Team HP")), FString::Printf(TEXT("%.1f%%"), Frame.Teammate().Health));
    }
    else if (Page == EPage::Settings)
    {
        Box(0, 132, Column, 220, Row);
        Text(L(TEXT("画面预设"), TEXT("Graphics")), 20, 159, 300, 13, Amber);
        Text(L(TEXT("主音量"), TEXT("Volume")), 20, 264, 280, 13, Amber);
        Text(FString::Printf(TEXT("%d%%"), DraftVolume), 315, 264, 86, 12, Ink, true);
        Box(90, 313, 242, 5, Rule);
        if (DraftVolume > 0) { Box(90, 313, 242 * DraftVolume / 100.0, 5, Mint); }
    }
    else if (Page == EPage::Keys)
    {
        const TCHAR* Drive[][2] = {
            {TEXT("W / S"), L(TEXT("前进 / 倒车"), TEXT("Forward / reverse"))},
            {L(TEXT("空格"), TEXT("Space")), L(TEXT("行车制动"), TEXT("Brake"))},
            {TEXT("Shift"), L(TEXT("点按提高限速，长按逐级降低"), TEXT("Tap to raise limit, hold to lower"))},
            {TEXT("P"), L(TEXT("驻车 / 解除驻车"), TEXT("Set / release parking brake"))},
            {TEXT("E"), L(TEXT("整车进站并驻车后装卸"), TEXT("Load / unload when parked in zone"))},
            {TEXT("A / D"), L(TEXT("向左 / 向右转向"), TEXT("Steer left / right"))},
            {L(TEXT("鼠标右键"), TEXT("RMB")), L(TEXT("驾驶时按住保舵"), TEXT("Hold steering while driving"))},
        };
        const TCHAR* View[][2] = {
            {TEXT("F / V"), L(TEXT("车内外切换 / 全图"), TEXT("Cab or chase / full map"))},
            {TEXT("C / N"), L(TEXT("镜头回正 / 收放导航屏"), TEXT("Center view / fold navigation"))},
            {L(TEXT("移动 / 左拖"), TEXT("Mouse / LMB")), L(TEXT("车内转头 / 车外环视"), TEXT("Look around / orbit outside"))},
            {L(TEXT("全图拖动"), TEXT("Map drag")), L(TEXT("左键平移，右键旋转，滚轮缩放"), TEXT("LMB pan, RMB rotate, wheel zoom"))},
            {TEXT("Esc"), L(TEXT("打开菜单 / 返回上一级"), TEXT("Open menu / go back"))},
            {bOnline ? TEXT("R") : L(TEXT("方向键"), TEXT("Arrows")), bOnline
                ? L(TEXT("提示可重连时重连本局"), TEXT("Reconnect when prompted"))
                : L(TEXT("切换菜单选项"), TEXT("Navigate menu"))},
            {TEXT("Enter"), bOnline ? L(TEXT("驾驶中仅按提示复位并重连"), TEXT("In cab: reset only when asked"))
                : L(TEXT("确认当前高亮选项"), TEXT("Confirm highlighted choice"))},
        };
        const auto KeyGroup = [&](double X, const TCHAR* Heading, const auto& Rows)
        {
            Box(X, 132, Column, 258, Row);
            Text(Heading, X + 16, 155, Column - 32, 14, Amber);
            double Y = 190;
            for (const auto& Item : Rows)
            {
                Box(X + 16, Y - 15, Column - 32, 1, Rule);
                Box(X + 16, Y - 11, 100, 23, Cap);
                Text(Item[0], X + 20, Y, 92, 10, Ink, true);
                Text(Item[1], X + 128, Y, Column - 144, 11.5, Ink);
                Y += 30;
            }
        };
        KeyGroup(0, L(TEXT("行驶与装卸"), TEXT("Driving and cargo")), Drive);
        KeyGroup(Right, bOnline ? L(TEXT("视角与联机"), TEXT("View and network"))
            : L(TEXT("视角与菜单"), TEXT("View and menu")), View);
    }
    const TCHAR* MainLabels[] = {
        L(TEXT("继续驾驶"), TEXT("Resume")),
        bOnline ? L(TEXT("房间信息"), TEXT("Room details")) : L(TEXT("重新开始"), TEXT("Restart")),
        L(TEXT("按键说明"), TEXT("Controls")),
        L(TEXT("游戏设置"), TEXT("Settings")),
        bOnline ? L(TEXT("暂时离开房间"), TEXT("Leave seat")) : L(TEXT("结束本局"), TEXT("End trip"))
    };
    const TCHAR* SettingsLabels[] = {
        L(TEXT("中"), TEXT("Medium")), L(TEXT("高"), TEXT("High")), L(TEXT("最高"), TEXT("Epic")),
        TEXT("-"), TEXT("+"), L(TEXT("取消"), TEXT("Cancel")), L(TEXT("应用设置"), TEXT("Apply"))
    };
    for (int32 I = 0; I < Count(); ++I)
    {
        const auto B = Button(I);
        const bool bActive = I == Selected;
        const bool bPreset = Page == EPage::Settings && I < 3 && I + 1 == DraftQuality;
        const FLinearColor TextColor = bActive ? Base : Ink;
        const TCHAR* Caption = L(TEXT("返回暂停菜单"), TEXT("Back to menu"));
        if (Page == EPage::Main) { Caption = MainLabels[I]; }
        else if (Page == EPage::Recovery)
        {
            Caption = I == 1 ? L(TEXT("暂时离开房间"), TEXT("Leave seat"))
                : Frame.CanRetry() ? L(TEXT("重连本局"), TEXT("Reconnect"))
                : L(TEXT("确认复位并重连"), TEXT("Confirm reset and reconnect"));
        }
        else if (Page == EPage::Settings) { Caption = SettingsLabels[I]; }
        else if (IsConfirmation())
        {
            Caption = I == 0 ? L(TEXT("取消"), TEXT("Cancel"))
                : Page == EPage::Restart ? L(TEXT("确认重开"), TEXT("Confirm restart"))
                : bOnline ? L(TEXT("确认离席"), TEXT("Confirm leave")) : L(TEXT("结束运输"), TEXT("End trip"));
        }
        Box(B.X, B.Y, B.W, B.H, bActive ? Amber : Page == EPage::Settings ? Cap : Row);
        if (bPreset) { Box(B.X + 12, B.Y + B.H - 5, B.W - 24, 2, bActive ? Base : Mint); }
        if (Page == EPage::Main)
        {
            Text(Caption, B.X + 18, B.Y + B.H / 2, B.W - 68, 14, TextColor);
            Text(L(TEXT("→"), TEXT(">")), B.X + B.W - 42, B.Y + B.H / 2, 26, 15, TextColor, true);
        }
        else { Text(Caption, B.X + 6, B.Y + B.H / 2, B.W - 12, 13, TextColor, true); }
    }
    const double Bottom = (Size.Y - P.Y) / S;
    Box(0, Bottom - 53, (Size.X - 2 * P.X) / S, 1, Rule);
    const auto Hint = [&](double X, const TCHAR* Key, const TCHAR* Action)
    {
        Box(X, Bottom - 39, 54, 22, Cap);
        Text(Key, X + 2, Bottom - 28, 50, 9.5, Ink, true);
        Text(Action, X + 62, Bottom - 28, 94, 10.5, Muted);
    };
    Hint(0, L(TEXT("方向键"), TEXT("Arrows")), L(TEXT("选择"), TEXT("Move")));
    Hint(154, TEXT("Enter"), L(TEXT("确认"), TEXT("Confirm")));
    Hint(308, TEXT("Esc"), Page == EPage::Main ? L(TEXT("继续驾驶"), TEXT("Resume")) : L(TEXT("返回"), TEXT("Back")));
    if (Page == EPage::Recovery && Frame.CanRetry()) { Hint(462, TEXT("R"), L(TEXT("重连本局"), TEXT("Reconnect"))); }
}
