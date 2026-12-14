#pragma once

#include "CoreMinimal.h"
#include "TianmenDeliveryLink.h"

namespace TianmenDriveHUD
{
enum class EMode { Cab, Trial, Delivery, Overview };

inline EMode SelectMode(bool bCab, bool bOverview, bool bDelivery)
{
    if (bCab) { return EMode::Cab; }
    if (bOverview) { return EMode::Overview; }
    return bDelivery ? EMode::Delivery : EMode::Trial;
}

struct FHint
{
    const TCHAR* Key;
    const TCHAR* Action;
};

struct FRow
{
    const TCHAR* Title;
    TArray<FHint, TInlineAllocator<5>> Items;
};
using FRows = TArray<FRow, TInlineAllocator<5>>;

inline FRows Controls(EMode Mode, bool bChinese, bool bParked, const FTianmenDeliveryFrame* Frame = nullptr)
{
    const auto L = [bChinese](const TCHAR* Chinese, const TCHAR* English) { return bChinese ? Chinese : English; };
    FRows Rows;
    if (Mode == EMode::Cab) { return Rows; }
    const TCHAR* Left = L(TEXT("左键"), TEXT("LMB"));
    const TCHAR* Right = L(TEXT("右键"), TEXT("RMB"));
    if (Mode == EMode::Overview)
    {
        Rows.Add({L(TEXT("全图"), TEXT("Map")), {
            {Left, L(TEXT("拖动平移"), TEXT("Drag to pan"))},
            {Right, L(TEXT("拖动旋转"), TEXT("Drag to orbit"))},
            {L(TEXT("滚轮"), TEXT("Wheel")), L(TEXT("缩放"), TEXT("Zoom"))},
            {TEXT("C"), L(TEXT("重置"), TEXT("Reset"))}, {TEXT("V"), L(TEXT("返回"), TEXT("Back"))}}});
        return Rows;
    }
    Rows.Add({L(TEXT("驾驶"), TEXT("Drive")), {
        {TEXT("W"), L(TEXT("前进"), TEXT("Forward"))}, {TEXT("S"), L(TEXT("倒车"), TEXT("Reverse"))},
        {TEXT("A"), L(TEXT("左转"), TEXT("Left"))}, {TEXT("D"), L(TEXT("右转"), TEXT("Right"))},
        {L(TEXT("空格"), TEXT("Space")), L(TEXT("制动"), TEXT("Brake"))}}});
    Rows.Add({L(TEXT("控制"), TEXT("Control")), {
        {TEXT("P"), bParked ? L(TEXT("松闸"), TEXT("Release")) : L(TEXT("驻车"), TEXT("Park"))},
        {Right, L(TEXT("按住保舵"), TEXT("Hold steering"))},
        {TEXT("Shift"), L(TEXT("轻点升档/长按降档"), TEXT("Tap up / hold down"))}}});
    Rows.Add({L(TEXT("视角"), TEXT("View")), {
        {TEXT("F"), L(TEXT("驾驶室"), TEXT("Cab"))}, {TEXT("V"), L(TEXT("全图"), TEXT("Map"))},
        {Left, L(TEXT("拖动环视"), TEXT("Drag to orbit"))}, {TEXT("C"), L(TEXT("回正"), TEXT("Center"))}}});
    if (Mode == EMode::Delivery)
    {
        FRow Job{L(TEXT("运输"), TEXT("Job")), {}};
        if (Frame && !Frame->bDone && !Frame->Player().bServiced)
        {
            Job.Items.Add({TEXT("E"), Frame->bPlayerB
                ? L(TEXT("到站驻车后装货"), TEXT("Load when parked at destination"))
                : L(TEXT("到站驻车后卸货"), TEXT("Unload when parked at destination"))});
        }
        Job.Items.Add({TEXT("Esc"), L(TEXT("返回大厅"), TEXT("Return to lobby"))});
        Rows.Add(MoveTemp(Job));
    }
    else
    {
        Rows.Add({L(TEXT("定位"), TEXT("Jump")), {
            {TEXT("1"), L(TEXT("山脚"), TEXT("Base"))}, {TEXT("2"), L(TEXT("山腰"), TEXT("Mid"))},
            {TEXT("3"), L(TEXT("上段"), TEXT("Upper"))}, {TEXT("4"), L(TEXT("会车湾"), TEXT("Bay"))},
            {TEXT("5"), L(TEXT("山顶"), TEXT("Summit"))}}});
        Rows.Add({L(TEXT("试驾"), TEXT("Trial")), {
            {TEXT("6"), L(TEXT("发卡弯"), TEXT("Hairpin"))}, {TEXT("7"), L(TEXT("护栏"), TEXT("Rail"))},
            {TEXT("8"), L(TEXT("临崖"), TEXT("Cliff"))}, {TEXT("R"), L(TEXT("复位"), TEXT("Reset"))}}});
    }
    return Rows;
}

inline FString ObstacleLabel(const FString& Obstacle, bool bChinese)
{
    if (!bChinese || Obstacle.IsEmpty()) { return Obstacle; }
    if (Obstacle == TEXT("Falling")) { return TEXT("车辆下坠中"); }
    if (Obstacle == TEXT("Sliding off the road")) { return TEXT("车辆正在滑出路面"); }
    if (Obstacle.StartsWith(TEXT("Off the road"))) { return TEXT("已驶离路面"); }
    if (Obstacle.StartsWith(TEXT("Resting on slope"))) { return TEXT("车辆停在坡面"); }
    if (Obstacle.StartsWith(TEXT("Guardrail"))) { return TEXT("碰到护栏"); }
    if (Obstacle.StartsWith(TEXT("Roadside wall"))) { return TEXT("碰到路边挡墙"); }
    if (Obstacle.StartsWith(TEXT("Truck"))) { return TEXT("碰到其他车辆"); }
    if (Obstacle.StartsWith(TEXT("Terrain"))) { return TEXT("碰到山体"); }
    if (Obstacle.StartsWith(TEXT("Road surface"))) { return TEXT("碰到路面"); }
    if (Obstacle.Contains(TEXT("support"))) { return TEXT("车轮失去支撑"); }
    return TEXT("碰到障碍物");
}

struct FPanel
{
    double X, Y, Width, Height, Scale;
};

constexpr double RowHeight = 34.0;
inline double RowStart(bool bChinese) { return bChinese ? 68.0 : 90.0; }

inline double SlotWidth(const TCHAR* Text)
{
    double Width = 0.0;
    for (; *Text; ++Text) { Width += *Text > 127 ? 17.0 : 9.0; }
    return Width;
}

inline double KeyWidth(const TCHAR* Key) { return FMath::Max(25.0, SlotWidth(Key) + 12.0); }

// Keep the chase card stable as its actions change. Longer legends can always widen it.
inline FVector2D PanelDesign(const FRows& Rows, bool bChinese, bool bMap, bool bFooter)
{
    double Width = bMap ? 0.0 : (bChinese ? 510.0 : 630.0);
    for (const auto& Row : Rows)
    {
        double X = RowStart(bChinese);
        for (const auto& Item : Row.Items)
        {
            X += KeyWidth(Item.Key) + 6 + SlotWidth(Item.Action) + 16;
        }
        Width = FMath::Max(Width, X);
    }
    return {Width, bMap ? 46.0 : 58.0 + RowHeight * Rows.Num() + (bFooter ? 32.0 : 0.0)};
}

inline FPanel FitPanel(FVector2D Viewport, FVector2D Design, bool bMap)
{
    const double Scale = FMath::Min3(FMath::Clamp(Viewport.Y / 1080.0, 0.8, 1.6),
        Viewport.X / (Design.X + 36.0), Viewport.Y * (bMap ? 0.095 : 0.47) / (Design.Y + 18.0));
    const double Width = Design.X * Scale;
    return {bMap ? (Viewport.X - Width) / 2.0 : 18.0 * Scale, 18.0 * Scale,
        Width, Design.Y * Scale, Scale};
}
}
