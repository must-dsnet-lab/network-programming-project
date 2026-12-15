#include "TianmenCabDisplays.h"
#include "TianmenCabNavigationHints.h"
#include "TianmenDeliveryLink.h"

#include "Algo/BinarySearch.h"
#include "CanvasItem.h"
#include "Dom/JsonObject.h"
#include "Engine/Canvas.h"
#include "Engine/Engine.h"
#include "Engine/Font.h"
#include "Engine/TextureRenderTarget2D.h"
#include "Kismet/KismetRenderingLibrary.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"

namespace TianmenCabDisplays
{
namespace
{
const FLinearColor Background(0.010f, 0.027f, 0.029f);
const FLinearColor Panel(0.019f, 0.052f, 0.053f);
const FLinearColor Rule(0.045f, 0.093f, 0.093f);
const FLinearColor TextColor(0.94f, 0.98f, 0.98f);
const FLinearColor Muted(0.64f, 0.80f, 0.81f);
const FLinearColor Accent(0.28f, 0.92f, 0.81f);
const FLinearColor InstructionYellow(1.0f, 0.74f, 0.24f);
const FLinearColor MandatoryRed(1.0f, 0.11f, 0.075f);
const FLinearColor Warning(1.0f, 0.52f, 0.20f);
const FLinearColor Confirmed(0.12f, 0.98f, 0.34f);

class FDashboardTextItem final : public FCanvasTextItem
{
public:
    using FCanvasTextItem::FCanvasTextItem;
    using FCanvasTextItem::GetTextSize;
};

class FDisplayCanvas
{
public:
    FDisplayCanvas(UObject* InWorldContext, UTextureRenderTarget2D* Target, FVector2D DesignSize, UFont* ChineseFont)
        : WorldContext(InWorldContext), Font(ChineseFont ? ChineseFont : UEngine::GetSmallFont()), bChinese(ChineseFont != nullptr)
    {
        if (WorldContext != nullptr && Target != nullptr)
        {
            FVector2D Size = FVector2D::ZeroVector;
            UKismetRenderingLibrary::BeginDrawCanvasToRenderTarget(WorldContext, Target, Canvas, Size, Context);
            Scale = Size / DesignSize;
        }
    }

    ~FDisplayCanvas()
    {
        if (Canvas != nullptr)
        {
            UTextureRenderTarget2D* Target = Context.RenderTarget.Get();
            UKismetRenderingLibrary::EndDrawCanvasToRenderTarget(WorldContext, Context);
            if (Target != nullptr && Target->bAutoGenerateMips)
            {
                // Canvas resolves mip 0. Refresh the smaller levels after drawing it.
                Target->UpdateResourceImmediate(false);
            }
        }
    }

    bool IsReady() const { return Canvas != nullptr; }
    const TCHAR* Label(const TCHAR* Chinese, const TCHAR* English) const { return bChinese ? Chinese : English; }

    void Box(FVector2D At, FVector2D Size, const FLinearColor& Color) const
    {
        Canvas->K2_DrawTexture(nullptr, At * Scale, Size * Scale, FVector2D::ZeroVector, FVector2D::UnitVector,
            Color, BLEND_Opaque);
    }

    void Line(FVector2D Start, FVector2D End, float Width, const FLinearColor& Color) const
    {
        Canvas->K2_DrawLine(Start * Scale, End * Scale, static_cast<float>(Width * Scale.X), Color);
    }

    void Text(const FString& Value, FVector2D At, double Size, const FLinearColor& Color = TextColor,
        bool bAlignRight = false, double MaxWidth = 0.0) const
    {
        if (Font == nullptr || Value.IsEmpty())
        {
            return;
        }

        const FVector2D ScreenPosition = At * Scale;
        const FVector2D Pixel(FMath::RoundToDouble(ScreenPosition.X), FMath::RoundToDouble(ScreenPosition.Y));
        const FText LabelText = FText::FromString(Value);
        const auto DrawLabel = [&](FDashboardTextItem& Item)
        {
            if (MaxWidth > 0.0)
            {
                const double Limit = MaxWidth * Scale.X;
                const double TextWidth = Item.GetTextSize(1.0f).X;
                if (TextWidth > Limit) { Item.Scale *= Limit / TextWidth; }
            }
            if (bAlignRight)
            {
                Item.Position.X = FMath::RoundToDouble(Pixel.X - Item.GetTextSize(1.0f).X);
            }
            Canvas->DrawItem(Item);
        };
        if (Font->FontCacheType == EFontCacheType::Runtime)
        {
            // Request glyphs at the render target's size instead of enlarging a small cached font.
            FSlateFontInfo RasterFont = Font->GetLegacySlateFontInfo();
            RasterFont.Size = FMath::Max(1.0f, FMath::RoundToFloat(RasterFont.Size * Size * Scale.Y));
            FDashboardTextItem Item(Pixel, LabelText, RasterFont, Color);
            DrawLabel(Item);
            return;
        }

        FDashboardTextItem Item(Pixel, LabelText, Font, Color);
        Item.Scale = Scale * Size;
        DrawLabel(Item);
    }

private:
    UObject* WorldContext;
    UFont* Font;
    bool bChinese;
    UCanvas* Canvas = nullptr;
    FVector2D Scale = FVector2D::UnitVector;
    FDrawToRenderTargetContext Context;
};

bool ReadVector(const FJsonObject& Object, const TCHAR* Field, FVector& OutVector)
{
    const TArray<TSharedPtr<FJsonValue>>* Values = nullptr;
    if (!Object.TryGetArrayField(Field, Values) || Values->Num() != 3)
    {
        return false;
    }

    for (int32 Component = 0; Component < 3; ++Component)
    {
        if (!(*Values)[Component]->TryGetNumber(OutVector[Component]) || !FMath::IsFinite(OutVector[Component]))
        {
            return false;
        }
    }
    return true;
}

bool ReadRoadSamples(const FJsonObject& Root, FRoute& Route)
{
    FVector Origin;
    const TArray<TSharedPtr<FJsonValue>>* Entries = nullptr;
    if (!ReadVector(Root, TEXT("origin_rover_m"), Origin)
        || !Root.TryGetArrayField(TEXT("road_samples"), Entries) || Entries->Num() < 2)
    {
        return false;
    }

    Route.Samples.Reserve(Entries->Num());
    for (const TSharedPtr<FJsonValue>& Entry : *Entries)
    {
        const TSharedPtr<FJsonObject>* Sample = nullptr;
        FRoadSample RoadSample;
        if (!Entry->TryGetObject(Sample)
            || !(*Sample)->TryGetNumberField(TEXT("s_m"), RoadSample.ChainageM)
            || !FMath::IsFinite(RoadSample.ChainageM)
            || (!Route.Samples.IsEmpty() && RoadSample.ChainageM <= Route.Samples.Last().ChainageM)
            || !ReadVector(**Sample, TEXT("center_m"), RoadSample.LocationCm))
        {
            return false;
        }

        // Match build_graybox.py's collision probes and the imported mesh's handedness.
        RoadSample.LocationCm = (RoadSample.LocationCm - Origin) * FVector(100.0, -100.0, 100.0);
        Route.Samples.Add(RoadSample);
    }
    return true;
}

bool ReadStations(const FJsonObject& Root, FRoute& Route)
{
    const TArray<TSharedPtr<FJsonValue>>* Entries = nullptr;
    if (!Root.TryGetArrayField(TEXT("stations"), Entries))
    {
        return false;
    }

    for (const TSharedPtr<FJsonValue>& Entry : *Entries)
    {
        const TSharedPtr<FJsonObject>* Fields = nullptr;
        FStation Station;
        double ChainageM;
        if (!Entry->TryGetObject(Fields)
            || !(*Fields)->TryGetStringField(TEXT("id"), Station.Id)
            || !(*Fields)->TryGetStringField(TEXT("name"), Station.Name)
            || !(*Fields)->TryGetNumberField(TEXT("station_m"), ChainageM)
            || !FMath::IsFinite(ChainageM)
            || ChainageM < Route.Samples[0].ChainageM || ChainageM > Route.Samples.Last().ChainageM)
        {
            return false;
        }

        const int32 After = Algo::LowerBoundBy(Route.Samples, ChainageM, &FRoadSample::ChainageM);
        const FRoadSample& A = Route.Samples[FMath::Max(0, After - 1)];
        const FRoadSample& B = Route.Samples[After];
        const double Fraction = After == 0 ? 0.0 : (ChainageM - A.ChainageM) / (B.ChainageM - A.ChainageM);
        Station.ChainageM = ChainageM;
        Station.LocationCm = FMath::Lerp(A.LocationCm, B.LocationCm, Fraction);
        Route.Stations.Add(MoveTemp(Station));
    }
    return true;
}

void ReadParkingBays(const FJsonObject& Root, FRoute& Route)
{
    const TArray<TSharedPtr<FJsonValue>>* Entries = nullptr;
    if (!Root.TryGetArrayField(TEXT("bays"), Entries)) { return; }

    for (const TSharedPtr<FJsonValue>& Entry : *Entries)
    {
        const TSharedPtr<FJsonObject>* Fields = nullptr;
        const TArray<TSharedPtr<FJsonValue>>* Zone = nullptr;
        FParkingBay Bay{};
        if (Entry->TryGetObject(Fields) && (*Fields)->TryGetArrayField(TEXT("zone_m"), Zone)
            && Zone->Num() == 2 && (*Zone)[0]->TryGetNumber(Bay.StartM) && (*Zone)[1]->TryGetNumber(Bay.EndM)
            && Bay.StartM >= Route.Samples[0].ChainageM && Bay.StartM < Bay.EndM
            && Bay.EndM <= Route.Samples.Last().ChainageM)
        {
            Route.Bays.Add(Bay);
        }
    }
}
}

bool ParseRouteJson(const FString& Source, FRoute& OutRoute)
{
    OutRoute = {};
    TSharedPtr<FJsonObject> Root;
    int32 SchemaVersion = 0;
    FRoute Data;
    if (!FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Source), Root) || !Root.IsValid()
        || !Root->TryGetNumberField(TEXT("schema_version"), SchemaVersion) || SchemaVersion != 1
        || !ReadRoadSamples(*Root, Data) || !ReadStations(*Root, Data))
    {
        return false;
    }
    ReadParkingBays(*Root, Data);
    OutRoute = MoveTemp(Data);
    return true;
}

bool LoadRoute(FRoute& OutRoute)
{
    OutRoute = {};
    const FString Path = FPaths::Combine(FPaths::ProjectContentDir(), TEXT("Tianmen/Data/TianmenRoadDisplay.json"));
    FString Source;
    if (!FFileHelper::LoadFileToString(Source, *Path) || !ParseRouteJson(Source, OutRoute))
    {
        UE_LOG(LogTemp, Warning, TEXT("Tianmen cab navigation source is unavailable: %s"), *Path);
        return false;
    }

    UE_LOG(LogTemp, Display, TEXT("Tianmen cab navigation loaded %d road samples and %d stations"),
        OutRoute.Samples.Num(), OutRoute.Stations.Num());
    return true;
}

FVector2D ProjectRelativeCm(const FVector& PointCm, const FVector& VehicleCm, const FVector2D& Forward)
{
    const FVector2D Delta(PointCm - VehicleCm);
    const FVector2D Right(-Forward.Y, Forward.X);
    return FVector2D(Delta | Right, -(Delta | Forward));
}

double FindNearestRoadChainageM(const FRoute& Route, const FVector& LocationCm)
{
    double NearestChainageM = 0.0;
    double NearestDistanceSquared = TNumericLimits<double>::Max();
    for (const FRoadSample& Sample : Route.Samples)
    {
        // The switchbacks can share nearly identical XY coordinates at different heights.
        const double DistanceSquared = FVector::DistSquared(Sample.LocationCm, LocationCm);
        if (DistanceSquared < NearestDistanceSquared)
        {
            NearestDistanceSquared = DistanceSquared;
            NearestChainageM = Sample.ChainageM;
        }
    }
    return NearestChainageM;
}

FString TaskGearLabel(const FVehicleView& Vehicle, bool bChinese)
{
    if (Vehicle.bParked) { return bChinese ? TEXT("P 驻车") : TEXT("P PARK"); }
    if (Vehicle.bReverse) { return bChinese ? TEXT("R 倒车") : TEXT("R REVERSE"); }
    return bChinese ? TEXT("D 前进") : TEXT("D DRIVE");
}

FLinearColor FTaskAssignmentView::NextStepColor() const
{
    return bMustEnterBay ? MandatoryRed : InstructionYellow;
}

FString FTaskAssignmentView::Heading(bool bChinese) const
{
    if (Notice == EDriveNotice::Leaving) { return bChinese ? TEXT("正在退出") : TEXT("LEAVING"); }
    if (bLinkLost) { return LinkTitle; }
    switch (Notice)
    {
    case EDriveNotice::Online: return bChinese ? TEXT("本车已在线") : TEXT("BACK ONLINE");
    case EDriveNotice::Impact: return bChinese ? TEXT("碰到障碍") : TEXT("IMPACT");
    case EDriveNotice::Loaded: return bChinese ? TEXT("装货完成") : TEXT("LOADED");
    case EDriveNotice::Unloaded: return bChinese ? TEXT("卸货完成") : TEXT("UNLOADED");
    case EDriveNotice::PeerLost: return bChinese ? TEXT("队友断线") : TEXT("PEER OFFLINE");
    case EDriveNotice::PeerProtected: return bChinese ? TEXT("队友保护停车") : TEXT("PEER STOPPED");
    case EDriveNotice::PeerLeft: return bChinese ? TEXT("队友已退出") : TEXT("PEER LEFT");
    case EDriveNotice::AI: return bChinese ? TEXT("AI 驾驶中") : TEXT("AI DRIVING");
    case EDriveNotice::Finished: return bChinese ? TEXT("运输完成") : TEXT("COMPLETE");
    case EDriveNotice::Failed: return bChinese ? TEXT("运输中断") : TEXT("ENDED");
    default: break;
    }
    if (bLowHealth) { return bChinese ? TEXT("耐久过低") : TEXT("LOW DURABILITY"); }
    if (bMayMerge) { return bChinese ? TEXT("可并线") : TEXT("MERGE CLEAR"); }
    return bChinese ? TEXT("运输任务") : TEXT("TRANSPORT TASK");
}

FLinearColor FTaskAssignmentView::HeadingColor() const
{
    if (bLinkLost || Notice == EDriveNotice::Failed || Notice == EDriveNotice::Impact ||
        Notice == EDriveNotice::PeerLost || Notice == EDriveNotice::PeerProtected || Notice == EDriveNotice::PeerLeft)
    {
        return Warning;
    }
    if (Notice == EDriveNotice::None)
    {
        if (bLowHealth) { return Warning; }
        return bMayMerge ? Confirmed : TextColor;
    }
    return Notice == EDriveNotice::Leaving || Notice == EDriveNotice::AI ? Accent : Confirmed;
}

FTaskAssignmentView DeliveryTask(const FTianmenDeliveryFrame& Frame, bool bChinese)
{
    const auto Label = [bChinese](const TCHAR* Chinese, const TCHAR* English)
    {
        return bChinese ? Chinese : English;
    };
    FTaskAssignmentView Task;
    const auto& Player = Frame.Player();
    const auto& Other = Frame.Teammate();
    const bool bLong = Frame.Route == TEXT("long");
    const bool bMedium = Frame.Route == TEXT("medium");
    const TCHAR* Origin = bLong ? Label(TEXT("山脚总站"), TEXT("BASE DEPOT"))
        : bMedium ? Label(TEXT("山腰转运站"), TEXT("MID TRANSFER")) : Label(TEXT("上段补给站"), TEXT("UPPER SUPPLY"));
    const TCHAR* Material = bLong ? Label(TEXT("碎石"), TEXT("GRAVEL"))
        : bMedium ? Label(TEXT("成捆钢管"), TEXT("STEEL PIPES")) : Label(TEXT("袋装水泥"), TEXT("CEMENT"));
    const TCHAR* Leg = bLong ? Label(TEXT("长途"), TEXT("LONG"))
        : bMedium ? Label(TEXT("中途"), TEXT("MEDIUM")) : Label(TEXT("短途"), TEXT("SHORT"));
    const TCHAR* Difficulty = Frame.Difficulty == TEXT("hard") ? Label(TEXT("困难"), TEXT("HARD"))
        : Frame.Difficulty == TEXT("easy") ? Label(TEXT("简单"), TEXT("EASY")) : Label(TEXT("普通"), TEXT("NORMAL"));
    Task.TripLabel = FString::Printf(TEXT("%s · %s"), Leg, Difficulty);
    Task.Durability = FString::Printf(TEXT("%s %.1f%%"), Label(TEXT("耐久"), TEXT("HP")), Player.Health);
    Task.bLowHealth = Player.Health <= 25.0;
    Task.Destination = Frame.bPlayerB ? Origin : Label(TEXT("山顶工程站"), TEXT("SUMMIT WORKSITE"));
    if (Player.bServiced)
    {
        Task.Cargo = Frame.bPlayerB ? Label(TEXT("已装货"), TEXT("LOADED")) : Label(TEXT("已卸货"), TEXT("UNLOADED"));
    }
    else { Task.Cargo = Player.bLoaded ? Label(TEXT("满载"), TEXT("LOADED")) : Label(TEXT("空载"), TEXT("EMPTY")); }
    Task.Cargo = FString::Printf(TEXT("%s · %s"), Material, *Task.Cargo);
    Task.Teammate = Frame.bPlayerB ? TEXT("A ") : TEXT("B ");
    if (Frame.Peer == TEXT("offline")) { Task.Teammate += Label(TEXT("车已断线"), TEXT("OFFLINE")); }
    else if (Frame.Peer == TEXT("ai")) { Task.Teammate += Label(TEXT("车 AI 驾驶"), TEXT("AI DRIVING")); }
    else if (Frame.Peer == TEXT("protected")) { Task.Teammate += Label(TEXT("车控制中断"), TEXT("CONTROL LOST")); }
    else if (Frame.Peer == TEXT("left")) { Task.Teammate += Label(TEXT("车已退出"), TEXT("LEFT")); }
    else if (Frame.Peer == TEXT("waiting")) { Task.Teammate += Label(TEXT("车未入场"), TEXT("WAITING")); }
    else if (Other.bServiced)
    {
        Task.Teammate += Frame.bPlayerB ? Label(TEXT("车已卸货"), TEXT("UNLOADED")) : Label(TEXT("车已装货"), TEXT("LOADED"));
    }
    else if (Other.bParked) { Task.Teammate += Label(TEXT("车已驻车"), TEXT("PARKED")); }
    else if (Other.SpeedMps > 0.0) { Task.Teammate += Label(TEXT("车行驶中"), TEXT("MOVING")); }
    else { Task.Teammate += Label(TEXT("车已停稳"), TEXT("STOPPED")); }
    const bool bPassing = Frame.Phase == TEXT("passing");
    const bool bReady = Frame.Phase == TEXT("ready_to_pass");
    const bool bWaiting = Frame.Phase == TEXT("waiting") && !Other.bServiced;
    const bool bMerge = Frame.Phase == TEXT("ready_to_merge");
    const bool bYield = Frame.YieldingTruck == (Frame.bPlayerB ? TEXT("B") : TEXT("A"));
    if (Frame.bDone)
    {
        Task.NextStep = Frame.bSuccess ? Label(TEXT("运输完成"), TEXT("DELIVERY COMPLETE"))
            : Label(TEXT("运输失败"), TEXT("DELIVERY FAILED"));
        if (!Frame.bSuccess && Frame.Reason == TEXT("fall"))
        {
            Task.NextStep = Frame.FallingTruck + Label(TEXT(" 车坠落"), TEXT(" FELL"));
        }
        else if (!Frame.bSuccess && Frame.Reason == TEXT("damage"))
        {
            Task.NextStep = Label(TEXT("车辆耐久耗尽"), TEXT("TRUCK DISABLED"));
        }
    }
    else if (Frame.InputBlocked())
    {
        Task.bLinkLost = Frame.LinkLost();
        if (Task.bLinkLost)
        {
            Task.Teammate = Label(TEXT("暂无数据"), TEXT("NO DATA"));
            Task.LinkTitle = Label(TEXT("本车控制"), TEXT("DRIVER LINK"));
        }
        if (Frame.Status == TEXT("reconnecting")) { Task.NextStep = Label(TEXT("已中断 · R 重试"), TEXT("LINK LOST / R RETRY")); }
        else if (Frame.Status == TEXT("host_offline") || Frame.Status == TEXT("host_retry"))
        {
            Task.LinkTitle = Frame.CanRetry() ? Label(TEXT("运输暂停"), TEXT("TRIP PAUSED"))
                : Label(TEXT("主控断线"), TEXT("HOST OFFLINE"));
            Task.NextStep = Frame.CanRetry() ? Label(TEXT("R 重试"), TEXT("R RETRY"))
                : Label(TEXT("等待上线"), TEXT("WAIT FOR NETWORK"));
        }
        else if (Frame.Status == TEXT("both_offline"))
        {
            Task.LinkTitle = Label(TEXT("全车断线"), TEXT("BOTH OFFLINE"));
            Task.NextStep = Label(TEXT("运输暂停"), TEXT("TRIP PAUSED"));
        }
        else if (Frame.Status == TEXT("reset_required"))
        {
            Task.LinkTitle = Label(TEXT("保护停车"), TEXT("SAFETY STOP"));
            Task.NextStep = Label(TEXT("Enter 复位并重试"), TEXT("ENTER RESET + RETRY"));
        }
        else if (Frame.Status == TEXT("offline")) { Task.NextStep = Label(TEXT("已断线 · 等待"), TEXT("WAIT FOR NETWORK")); }
        else if (Frame.Status == TEXT("login_required")) { Task.NextStep = Label(TEXT("Alt+Tab 回大厅"), TEXT("ALT+TAB TO SIGN IN")); }
        else if (Frame.Status == TEXT("retrying")) { Task.NextStep = Label(TEXT("正在重试…"), TEXT("RECONNECTING")); }
        else if (Frame.Status == TEXT("waiting")) { Task.NextStep = Label(TEXT("等待队友"), TEXT("WAIT FOR TEAMMATE")); }
        else { Task.NextStep = Label(TEXT("已暂停"), TEXT("PAUSED")); }
    }
    else if (Player.bServiced)
    {
        Task.NextStep = Frame.bPlayerB ? Label(TEXT("等待 A 车卸货"), TEXT("WAIT FOR A TO UNLOAD"))
            : Label(TEXT("等待 B 车装货"), TEXT("WAIT FOR B TO LOAD"));
    }
    else if (Player.bInZone)
    {
        if (Player.SpeedMps > 0.0) { Task.NextStep = Label(TEXT("制动停车"), TEXT("BRAKE TO STOP")); }
        else if (!Player.bParked) { Task.NextStep = Label(TEXT("P 驻车"), TEXT("P PARK")); }
        else if (Frame.bPlayerB) { Task.NextStep = Label(TEXT("E 装货"), TEXT("E LOAD")); }
        else
        {
            Task.NextStep = Label(TEXT("E 卸货"), TEXT("E UNLOAD"));
            Task.bIsUnloadStep = true;
        }
    }
    else if (bWaiting && bYield)
    {
        // Only the authoritative assignment may turn a distance preview into an entry order.
        Task.bMustEnterBay = true;
        Task.NextStep = Player.bParked ? Label(TEXT("P 松闸 · 必须入湾"), TEXT("P RELEASE / ENTER BAY"))
            : Label(TEXT("必须入湾 · 停稳按 P"), TEXT("ENTER BAY / STOP + P"));
    }
    else if (bWaiting && !Frame.YieldingTruck.IsEmpty())
    {
        Task.NextStep = Frame.bPlayerB ? Label(TEXT("湾前等 A 车"), TEXT("WAIT BEFORE BAY FOR A"))
            : Label(TEXT("湾前等 B 车"), TEXT("WAIT BEFORE BAY FOR B"));
    }
    else if ((bReady || bPassing) && bYield)
    {
        Task.NextStep = Frame.bPlayerB ? Label(TEXT("等 A 车通过"), TEXT("WAIT FOR A TO PASS"))
            : Label(TEXT("等 B 车通过"), TEXT("WAIT FOR B TO PASS"));
    }
    else if (bMerge && bYield)
    {
        Task.bMayMerge = true;
        Task.NextStep = Player.bParked ? Label(TEXT("P 松闸后出湾"), TEXT("P RELEASE AND MERGE"))
            : Label(TEXT("低速并回主路"), TEXT("MERGE SLOWLY"));
    }
    else if (Player.bParked) { Task.NextStep = Label(TEXT("P 解除驻车"), TEXT("P RELEASE BRAKE")); }
    else if (bReady || bPassing) { Task.NextStep = Label(TEXT("低速会车"), TEXT("PASS SLOWLY")); }
    else if (Frame.bPlayerB) { Task.NextStep = Label(TEXT("驶往装货区"), TEXT("DRIVE TO LOAD BAY")); }
    else { Task.NextStep = Label(TEXT("驶往卸货区"), TEXT("DRIVE TO UNLOAD BAY")); }

    if (!Frame.bDone && !Frame.InputBlocked() && (Frame.Peer.IsEmpty() || Frame.Peer == TEXT("ai"))
        && !Player.bServiced && !Other.bServiced)
    {
        if (bWaiting) { Task.Teammate += Label(TEXT(" · 待会车"), TEXT(" / APPROACH")); }
        else if (bReady) { Task.Teammate += Label(TEXT(" · 准备会车"), TEXT(" / READY TO PASS")); }
        else if (bPassing) { Task.Teammate += Label(TEXT(" · 会车中"), TEXT(" / PASSING")); }
        else if (bMerge && !Frame.YieldingTruck.IsEmpty())
        {
            Task.Teammate += bYield ? Label(TEXT(" · 已通过"), TEXT(" / PASSED"))
                : Label(TEXT(" · 可并线"), TEXT(" / MERGE CLEAR"));
        }
        else if (Frame.Phase == TEXT("complete")) { Task.Teammate += Label(TEXT(" · 会车完成"), TEXT(" / PASSED")); }
        else if (Frame.Phase == TEXT("aborted")) { Task.Teammate += Label(TEXT(" · 会车中断"), TEXT(" / ABORTED")); }
    }
    return Task;
}

FTaskAssignmentView ApplyDeliveryFrame(const FTianmenDeliveryFrame& Frame, FVehicleView& Vehicle,
    const FTianmenDeliveryFeedback* Feedback)
{
    const auto& Player = Frame.Player();
    Vehicle.SpeedKmh = Player.SpeedMps * 3.6;
    Vehicle.bParked = Player.bParked;
    Vehicle.bReverse = Player.bReversing;
    Vehicle.StartM = Frame.StartM;
    Vehicle.EndM = Frame.EndM;
    Vehicle.BayCenterM = Frame.BayCenterM;
    const bool bChinese = Vehicle.ChineseFont != nullptr;
    auto Assignment = DeliveryTask(Frame, bChinese);
    if (Feedback)
    {
        Assignment.SignalStep = Feedback->SignalStep;
        Assignment.Notice = Feedback->Notice;
        if (Feedback->Notice == EDriveNotice::Leaving)
        {
            Assignment.bLinkLost = Assignment.bMustEnterBay = Assignment.bMayMerge = false;
            Assignment.LinkTitle = bChinese ? TEXT("正在退出") : TEXT("LEAVING");
            Assignment.NextStep = bChinese ? TEXT("返回大厅") : TEXT("RETURNING");
            return Assignment;
        }
    }
    if (!Vehicle.bParked && !Vehicle.bReverse && !Vehicle.SpeedLimitKmh && !Player.bInZone && !Player.bServiced
        && !Frame.bDone && !Frame.InputBlocked() && Vehicle.SpeedKmh < 0.1 && Frame.YieldingTruck.IsEmpty())
    {
        Assignment.NextStep = bChinese ? TEXT("轻点 Shift 升档") : TEXT("TAP SHIFT TO SELECT SPEED");
    }
    return Assignment;
}

// Replace stale vehicle data on both instruments. Keep the two text baselines
// completely clear of the moving scan bands, even on the small navigation screen.
static void DrawSignalPanel(const FDisplayCanvas& Screen, const FTaskAssignmentView& Task, double Height)
{
    constexpr double Width = 640.0;
    const double Mid = Height * 0.5;
    if (Task.Notice == EDriveNotice::Leaving)
    {
        Screen.Box({0, 0}, {Width, Height}, Background);
        Screen.Box({76, Mid - 70}, {8, 140}, Accent);
        Screen.Text(Task.LinkTitle, {114, Mid - 76}, 4.9, TextColor, false, 462);
        Screen.Text(Task.NextStep, {114, Mid + 15}, 3.0, Muted);
        return;
    }
    const FLinearColor Dark(0.037f, 0.009f, 0.007f), Band(0.23f, 0.038f, 0.012f);
    const FLinearColor Edge(0.95f, 0.18f, 0.033f);
    Screen.Box({0, 0}, {Width, Height}, Dark);
    Screen.Box({0, 0}, {Width, 34}, Band);
    Screen.Box({0, Height - 34}, {Width, 34}, Band);
    Screen.Box({0, 28}, {Width, 6}, Edge);
    Screen.Box({0, Height - 34}, {Width, 6}, Edge);
    // Crossed-out reception bars remain recognizable with navigation folded or at a glance.
    for (int I = 0; I < 4; ++I)
    {
        const double H = 28.0 + I * 27;
        Screen.Box({52.0 + I * 27, Mid + 52 - H}, {17, H}, Warning);
    }
    Screen.Line({43, Mid - 61}, {157, Mid + 57}, 23, Dark);
    Screen.Line({43, Mid - 61}, {157, Mid + 57}, 10, Edge);
    Screen.Text(Task.LinkTitle, {201, Mid - 90}, 4.6, Warning, false, 406);
    Screen.Text(Task.NextStep, {201, Mid - 2}, 4.45, TextColor, false, 406);
    if (!Task.SignalStep) { return; }
    // Three broken streaks cross each margin in opposite directions at 15 Hz.
    for (int I = 0; I < 3; ++I)
    {
        const double X = (Task.SignalStep * 41 + 197 * I) % 500;
        Screen.Box({X, 5.0 + I * 9}, {128, 6}, I == 1 ? Warning : Edge);
        Screen.Box({Width - X - 128, Height - 11.0 - I * 9}, {128, 6}, I == 1 ? Edge : Warning);
    }
    const double Scan = 41.0 + (Height - 92.0) * (Task.SignalStep - 1) / 17.0;
    Screen.Box({0, Scan}, {168, 10}, Band);
    Screen.Box({10, Scan + 2}, {76, 5}, Edge);
}

bool DrawTask(UObject* WorldContext, UTextureRenderTarget2D* Target, const FVehicleView& Vehicle,
    const FTaskAssignmentView& Assignment)
{
    constexpr double Width = 640.0;
    constexpr double Height = 310.0;
    constexpr double Divider = 416.0;
    constexpr double TaskLeft = 22.0;
    constexpr double VehicleLeft = Divider + 18.0;
    constexpr double TaskWidth = Divider - TaskLeft - 20.0;
    constexpr double VehicleWidth = Width - VehicleLeft - 22.0;
    FDisplayCanvas Screen(WorldContext, Target, FVector2D(Width, Height), Vehicle.ChineseFont);
    if (!Screen.IsReady())
    {
        return false;
    }

    if (Assignment.ReplacesInstruments())
    {
        DrawSignalPanel(Screen, Assignment, Height);
        return true;
    }
    Screen.Box(FVector2D::ZeroVector, FVector2D(Width, Height), Background);
    Screen.Box(FVector2D(0, 0), FVector2D(Width, 56), Panel);
    Screen.Box(FVector2D(0, 55), FVector2D(Width, 2), Rule);
    Screen.Text(Assignment.Heading(Vehicle.ChineseFont != nullptr), FVector2D(TaskLeft, 6), 3.0,
        Assignment.HeadingColor(), false, 213.0);
    if (!Assignment.TripLabel.IsEmpty())
    {
        Screen.Text(Assignment.TripLabel, FVector2D(244, 12), 2.1, Muted, false, Divider - 259.0);
    }
    Screen.Text(Screen.Label(TEXT("车况"), TEXT("VEHICLE")), FVector2D(VehicleLeft, 11), 2.4);
    Screen.Line(FVector2D(Divider, 16), FVector2D(Divider, Height - 22), 2.0f, Rule);

    const auto Field = [](const TCHAR* Label, const FString& Value, const TCHAR* Separator = TEXT("  "))
    {
        return FString::Printf(TEXT("%s%s%s"), Label, Separator, *Value);
    };
    const auto DrawTaskLine = [&](const FString& Text, double Y, double Size, const FLinearColor& Color = TextColor)
    {
        Screen.Text(Text, FVector2D(TaskLeft, Y), Size, Color, false, TaskWidth);
    };
    if (Assignment.NextStep.IsEmpty() && Assignment.Destination.IsEmpty())
    {
        DrawTaskLine(Screen.Label(TEXT("暂无运输任务"), TEXT("NO TRANSPORT TASK")), 106.0, 3.3);
        if (!Vehicle.ScenarioLabel.IsEmpty())
        {
            DrawTaskLine(Field(Screen.Label(TEXT("场景"), TEXT("SITE")), Vehicle.ScenarioLabel), 173.0, 2.25, Muted);
        }
    }
    else
    {
        const TCHAR* AssignmentSeparator = Screen.Label(TEXT("："), TEXT(": "));
        double Y = 69.0;
        if (!Assignment.NextStep.IsEmpty())
        {
            DrawTaskLine(Screen.Label(TEXT("下一步"), TEXT("NEXT STEP")), Y, 2.05, Accent);
            DrawTaskLine(Assignment.NextStep, Y + 31.0, 3.45, Assignment.NextStepColor());
            Y += 87.0;
        }
        if (!Assignment.Destination.IsEmpty())
        {
            DrawTaskLine(Field(Screen.Label(TEXT("目的地"), TEXT("DESTINATION")), Assignment.Destination,
                AssignmentSeparator), Y, 2.55);
            Y += 54.0;
        }
        if (!Assignment.Cargo.IsEmpty())
        {
            DrawTaskLine(Field(Screen.Label(TEXT("货物"), TEXT("CARGO")), Assignment.Cargo,
                AssignmentSeparator), Y, 2.0, Muted);
            Y += 30.0;
        }
        if (!Assignment.Teammate.IsEmpty())
        {
            DrawTaskLine(Field(Screen.Label(TEXT("队友"), TEXT("TEAMMATE")), Assignment.Teammate,
                AssignmentSeparator), Y, 2.0, Muted);
        }
    }

    const auto DrawVehicleLine = [&](const FString& Text, double Y, double Size, const FLinearColor& Color)
    {
        Screen.Text(Text, FVector2D(VehicleLeft, Y), Size, Color, false, VehicleWidth);
    };
    DrawVehicleLine(TaskGearLabel(Vehicle, Vehicle.ChineseFont != nullptr), 79.0, 3.65, Accent);
    const FString Limit = Vehicle.SpeedLimitKmh > 0
        ? FString::Printf(TEXT("%d km/h"), Vehicle.SpeedLimitKmh)
        : Screen.Label(TEXT("未设置"), TEXT("UNSET"));
    DrawVehicleLine(Field(Screen.Label(TEXT("限速"), TEXT("LIMIT")), Limit), 137.0, 2.10, TextColor);
    DrawVehicleLine(Field(Screen.Label(TEXT("车速"), TEXT("SPEED")),
        FString::Printf(TEXT("%.1f km/h"), Vehicle.SpeedKmh)), 177.0, 2.10, Muted);
    if (Vehicle.bOffRoad)
    {
        DrawVehicleLine(Screen.Label(TEXT("驶离路面"), TEXT("OFF ROAD")), 230.0, 2.35, Warning);
    }
    else if (!Assignment.Durability.IsEmpty())
    {
        DrawVehicleLine(Assignment.Durability, 230.0, 2.15, Assignment.bLowHealth ? Warning : TextColor);
    }
    else if (!Vehicle.bParked && !Vehicle.bReverse && Vehicle.SpeedKmh < 0.5)
    {
        DrawVehicleLine(Screen.Label(TEXT("待起步"), TEXT("READY")), 230.0, 2.25, Muted);
    }
    return true;
}

bool DrawNavigation(UObject* WorldContext, UTextureRenderTarget2D* Target, const FVehicleView& Vehicle,
    const FRoute& Route, TConstArrayView<FVector> OtherTruckLocationsCm, const FTaskAssignmentView& Task)
{
    constexpr double Width = 640.0;
    constexpr double Height = 358.0;
    FDisplayCanvas Screen(WorldContext, Target, FVector2D(Width, Height), Vehicle.ChineseFont);
    if (!Screen.IsReady())
    {
        return false;
    }

    if (Task.ReplacesInstruments())
    {
        DrawSignalPanel(Screen, Task, Height);
        return true;
    }
    const FLinearColor MapBackground(0.006f, 0.016f, 0.023f);
    Screen.Box(FVector2D::ZeroVector, FVector2D(Width, Height), MapBackground);
    if (Route.Samples.Num() < 2)
    {
        Screen.Text(Screen.Label(TEXT("路线数据不可用"), TEXT("ROUTE DATA UNAVAILABLE")),
            FVector2D(44, 144), 3.7);
        return true;
    }

    constexpr double SidePanelWidth = 172.0;
    const FLinearColor SidePanel(0.012f, 0.030f, 0.040f);
    Screen.Box(FVector2D::ZeroVector, FVector2D(SidePanelWidth, Height), SidePanel);
    Screen.Line(FVector2D(SidePanelWidth, 12), FVector2D(SidePanelWidth, Height - 12), 2.0f, Rule);

    // Retain about 180 m of cross-road coverage in the narrower map viewport.
    constexpr double PixelsPerCm = 0.024;
    constexpr double LocalChainageRadiusM = 110.0;
    const FVector2D OwnMarker((SidePanelWidth + Width) / 2, 275);
    const double FocusChainageM = FindNearestRoadChainageM(Route, Vehicle.LocationCm);
    const double Heading = FMath::DegreesToRadians(Vehicle.HeadingDegrees);
    const FVector2D Forward(FMath::Cos(Heading), FMath::Sin(Heading));
    const FNavigationHints Hints = Vehicle.bOffRoad ? FNavigationHints{}
        : FindNavigationHints(Route, Vehicle.LocationCm, Forward, OtherTruckLocationsCm, Vehicle.BayCenterM);
    const auto DrawDistance = [&](const TCHAR* Label, const TOptional<int32>& Distance, double Y)
    {
        constexpr double LineWidth = SidePanelWidth - 28.0;
        Screen.Text(Label, FVector2D(16, Y), 3.35, Muted, false, LineWidth);
        const FString Value = Distance.IsSet() ? FString::Printf(TEXT("%d m"), *Distance) : TEXT("—");
        Screen.Text(Value, FVector2D(16, Y + 38), 4.05, Distance.IsSet() ? TextColor : Muted, false, LineWidth);
    };
    DrawDistance(Screen.Label(TEXT("前车"), TEXT("TRUCK")), Hints.VehicleM, 10.0);
    DrawDistance(Screen.Label(TEXT("急弯"), TEXT("BEND")), Hints.BendM, 124.0);
    DrawDistance(Hints.bAssignedBay ? Screen.Label(TEXT("会车湾"), TEXT("PASS BAY"))
        : Screen.Label(TEXT("停车湾"), TEXT("BAY")), Hints.BayM, 238.0);
    const auto ToScreen = [&](const FVector& PointCm)
    {
        return OwnMarker + ProjectRelativeCm(PointCm, Vehicle.LocationCm, Forward) * PixelsPerCm;
    };
    const FBox2D MapBounds(FVector2D(SidePanelWidth + 23, 87), FVector2D(Width - 23, 330));

    struct FMapLine
    {
        FVector2D A;
        FVector2D B;
        double HeightDeltaCm;
        bool bLocal;
    };
    TArray<FMapLine, TInlineAllocator<160>> Lines;
    FVector2D Previous = ToScreen(Route.Samples[0].LocationCm);
    for (int32 Index = 1; Index < Route.Samples.Num(); ++Index)
    {
        const FVector& Sample = Route.Samples[Index].LocationCm;
        const FVector2D Point = ToScreen(Sample);
        if (MapBounds.IsInside(Previous) && MapBounds.IsInside(Point))
        {
            const double RoadHeight = (Route.Samples[Index - 1].LocationCm.Z + Sample.Z) * 0.5;
            const double ChainageM = (Route.Samples[Index - 1].ChainageM + Route.Samples[Index].ChainageM) * 0.5;
            const bool bLocal = Vehicle.OnLeg(ChainageM) && FMath::Abs(ChainageM - FocusChainageM) <= LocalChainageRadiusM;
            Lines.Add({Previous, Point, RoadHeight - Vehicle.LocationCm.Z, bLocal});
        }
        Previous = Point;
    }
    Lines.Sort([](const FMapLine& A, const FMapLine& B)
    {
        return A.HeightDeltaCm < B.HeightDeltaCm;
    });
    const FLinearColor RoadCasing(0.005f, 0.014f, 0.016f);
    const FLinearColor LocalRoad(1.0f, 0.66f, 0.13f);
    constexpr float RoadWidth = 22.0f;
    constexpr float RoadCasingWidth = 32.0f;
    for (const bool bLocal : {false, true})
    {
        for (const FMapLine& Segment : Lines)
        {
            if (Segment.bLocal == bLocal)
            {
                Screen.Line(Segment.A, Segment.B, RoadCasingWidth, RoadCasing);
            }
        }
        for (const FMapLine& Segment : Lines)
        {
            if (Segment.bLocal != bLocal) { continue; }
            const float Elevation = FMath::Clamp(static_cast<float>(Segment.HeightDeltaCm / 4800.0), -1.0f, 1.0f);
            const FLinearColor ContextRoad = FMath::Lerp(FLinearColor(0.10f, 0.22f, 0.29f),
                FLinearColor(0.36f, 0.37f, 0.30f), Elevation * 0.5f + 0.5f);
            Screen.Line(Segment.A, Segment.B, RoadWidth, bLocal ? LocalRoad : ContextRoad);
        }
    }

    if (Hints.RoadDirection != 0)
    {
        // Anchor the chevrons to road chainage so they move with the map.
        constexpr double ArrowSpacingM = 24.0;
        const double FirstArrowM = FMath::CeilToDouble((FocusChainageM - LocalChainageRadiusM) / ArrowSpacingM)
            * ArrowSpacingM;
        for (double AtM = FirstArrowM; AtM <= FocusChainageM + LocalChainageRadiusM; AtM += ArrowSpacingM)
        {
            const double AheadM = (AtM - FocusChainageM) * Hints.RoadDirection;
            if (!Vehicle.OnLeg(AtM) || AheadM < 10.0 || AheadM > LocalChainageRadiusM - 4.0) { continue; }
            const int32 After = Algo::LowerBoundBy(Route.Samples, AtM, &FRoadSample::ChainageM);
            if (After == 0 || After == Route.Samples.Num()) { continue; }

            const FRoadSample& A = Route.Samples[After - 1];
            const FRoadSample& B = Route.Samples[After];
            const FVector2D Start = ToScreen(A.LocationCm);
            const FVector2D End = ToScreen(B.LocationCm);
            if (!MapBounds.IsInside(Start) || !MapBounds.IsInside(End)) { continue; }
            const double Along = (AtM - A.ChainageM) / (B.ChainageM - A.ChainageM);
            const FVector2D Center = FMath::Lerp(Start, End, Along);
            const FVector2D Direction = (End - Start).GetSafeNormal() * Hints.RoadDirection;
            const FVector2D Wing(-Direction.Y * 7.0, Direction.X * 7.0);
            const FVector2D Tip = Center + Direction * 9.0;
            const FVector2D Tail = Center - Direction * 7.0;
            Screen.Line(Tail - Wing, Tip, 5.5f, RoadCasing);
            Screen.Line(Tail + Wing, Tip, 5.5f, RoadCasing);
        }
    }

    const FStation* NearestStation = nullptr;
    double StationDistanceSquared = TNumericLimits<double>::Max();
    for (const FStation& Station : Route.Stations)
    {
        if (Vehicle.EndM > Vehicle.StartM && !FMath::IsNearlyEqual(Station.ChainageM, Vehicle.StartM, 0.1)
            && !FMath::IsNearlyEqual(Station.ChainageM, Vehicle.EndM, 0.1)) { continue; }
        const FVector2D At = ToScreen(Station.LocationCm);
        const double DistanceSquared = FVector::DistSquared(Station.LocationCm, Vehicle.LocationCm);
        if (MapBounds.IsInside(At) && DistanceSquared < StationDistanceSquared)
        {
            NearestStation = &Station;
            StationDistanceSquared = DistanceSquared;
        }
    }

    if (NearestStation)
    {
        const FVector2D At = ToScreen(NearestStation->LocationCm);
        Screen.Box(At - FVector2D(13, 13), FVector2D(26, 26), RoadCasing);
        Screen.Box(At - FVector2D(8, 8), FVector2D(16, 16), TextColor);
    }

    const FLinearColor MarkerInset(0.27f, 0.45f, 0.49f);
    // The map faces the same way as the truck. The cab is the upper compartment.
    Screen.Box(OwnMarker + FVector2D(-18, -26), FVector2D(36, 56), RoadCasing);
    Screen.Box(OwnMarker + FVector2D(-22, -17), FVector2D(44, 9), RoadCasing);
    Screen.Box(OwnMarker + FVector2D(-22, 14), FVector2D(44, 10), RoadCasing);
    Screen.Box(OwnMarker + FVector2D(-13, -21), FVector2D(26, 18), TextColor);
    Screen.Box(OwnMarker + FVector2D(-10, -17), FVector2D(20, 5), MarkerInset);
    Screen.Box(OwnMarker + FVector2D(-14, 0), FVector2D(28, 25), TextColor);
    Screen.Box(OwnMarker + FVector2D(-9, 5), FVector2D(18, 15), MarkerInset);

    constexpr double ScaleLabelRight = Width - 24.0;
    constexpr double ScaleBarEnd = ScaleLabelRight - 124.0;
    constexpr double ScaleBarStart = ScaleBarEnd - 2500.0 * PixelsPerCm;
    Screen.Line(FVector2D(ScaleBarStart, 37), FVector2D(ScaleBarEnd, 37), 4.0f, Muted);
    Screen.Line(FVector2D(ScaleBarStart, 29), FVector2D(ScaleBarStart, 39), 3.0f, Muted);
    Screen.Line(FVector2D(ScaleBarEnd, 29), FVector2D(ScaleBarEnd, 39), 3.0f, Muted);
    Screen.Text(TEXT("25 m"), FVector2D(ScaleLabelRight, 15), 3.1, Muted, true);
    return true;
}
}
