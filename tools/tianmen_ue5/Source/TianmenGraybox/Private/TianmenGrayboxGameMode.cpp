#include "TianmenGrayboxGameMode.h"

#include "Camera/CameraComponent.h"
#include "AudioDevice.h"
#include "Scalability.h"
#include "CanvasItem.h"
#include "Components/ChildActorComponent.h"
#include "Components/InputComponent.h"
#include "Components/SceneCaptureComponent2D.h"
#include "Components/SpotLightComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Components/TextRenderComponent.h"
#include "Engine/Canvas.h"
#include "Engine/Engine.h"
#include "Engine/Font.h"
#include "Engine/TargetPoint.h"
#include "Engine/World.h"
#include "EngineUtils.h"
#include "Fonts/CompositeFont.h"
#include "Fonts/SlateFontInfo.h"
#include "GameFramework/PlayerController.h"
#include "GameFramework/PlayerInput.h"
#include "HAL/PlatformMisc.h"
#include "InputKeyEventArgs.h"
#include "Math/RotationMatrix.h"
#include "Misc/App.h"
#include "Misc/CommandLine.h"
#include "Misc/Parse.h"
#include "Misc/Paths.h"
#include "ProceduralMeshComponent.h"
#include "TimerManager.h"
#include "TianmenCabDisplays.h"
#include "TianmenDeliveryLink.h"
#include "TianmenDeliveryMenu.h"
#include "TianmenBridgeProbe.h"
#include "TianmenGrayboxHUD.h"
#include "TianmenDriveHUD.h"
#include "TianmenDriveModel.h"
#include "TianmenGrayboxPlayerController.h"
#include "TianmenGrayboxRenderProbe.h"
#include "TianmenMenuScene.h"
#include "TianmenGrayboxTruck.h"

namespace TianmenDriveHUD
{
namespace
{
class FHUDLabel final : public FCanvasTextItem
{
public:
    using FCanvasTextItem::FCanvasTextItem;
    using FCanvasTextItem::GetTextSize;
};

// The cab font is a small dashboard subset. Never use it to lay out the pause pages.
TSharedPtr<const FCompositeFont> LoadMenuFont()
{
#if PLATFORM_WINDOWS
    const FString Root = FPlatformMisc::GetEnvironmentVariable(TEXT("WINDIR"));
    for (const TCHAR* Face : {TEXT("msyh.ttc"), TEXT("simhei.ttf"), TEXT("simsun.ttc")})
    {
        const FString File = FPaths::Combine(Root, TEXT("Fonts"), Face);
        if (!Root.IsEmpty() && FPaths::FileExists(File))
        {
            return MakeShared<FCompositeFont>(FName(TEXT("Regular")), File,
                EFontHinting::Default, EFontLoadingPolicy::LazyLoad);
        }
    }
#endif
    return nullptr;
}

// Rasterize at the viewport size. The public graybox also runs without the Chinese asset.
void Label(UCanvas& Canvas, UFont& Font, const FString& Value, double X, double CenterY,
    double Width, double Points, FLinearColor Color, bool bCentered = false,
    const TSharedPtr<const FCompositeFont>& Face = nullptr)
{
    const FText Text = FText::FromString(Value);
    const auto Paint = [&](FHUDLabel& Item)
    {
        const FVector2D Size = Item.GetTextSize(1.0f);
        const double Fit = FMath::Min(1.0, Width / FMath::Max(1.0, Size.X));
        Item.Scale *= Fit;
        Item.Position.X = FMath::RoundToDouble(X + (bCentered ? (Width - Size.X * Fit) * 0.5 : 0.0));
        Item.Position.Y = FMath::RoundToDouble(CenterY - Size.Y * Fit * 0.5);
        Canvas.DrawItem(Item);
    };
    if (Font.FontCacheType == EFontCacheType::Runtime)
    {
        auto Raster = Face ? FSlateFontInfo(Face, 12.0f, FName(TEXT("Regular"))) : Font.GetLegacySlateFontInfo();
        Raster.Size = FMath::Max(1.0f, FMath::RoundToFloat(Points));
        FHUDLabel Item(FVector2D::ZeroVector, Text, Raster, Color);
        // Canvas reads UFont's cache type even with an explicit Slate face.
        Item.Font = &Font;
        Paint(Item);
    }
    else
    {
        FHUDLabel Item(FVector2D::ZeroVector, Text, &Font, Color);
        Item.Scale = FVector2D(Points / 10.0, Points / 10.0);
        Paint(Item);
    }
}

const TCHAR* TrialLocation(FName Name, bool bChinese)
{
    if (Name == TEXT("Middle")) { return bChinese ? TEXT("山腰转运站") : TEXT("Mid station"); }
    if (Name == TEXT("Short")) { return bChinese ? TEXT("上段补给站") : TEXT("Upper supply"); }
    if (Name == TEXT("Summit")) { return bChinese ? TEXT("山顶工程站") : TEXT("Summit"); }
    if (Name == TEXT("BayTest")) { return bChinese ? TEXT("会车湾") : TEXT("Passing bay"); }
    if (Name == TEXT("Hairpin")) { return bChinese ? TEXT("发卡弯") : TEXT("Hairpin"); }
    if (Name == TEXT("GuardrailTest")) { return bChinese ? TEXT("护栏测试") : TEXT("Guardrail"); }
    if (Name == TEXT("ValleyEdgeTest")) { return bChinese ? TEXT("临崖测试") : TEXT("Valley edge"); }
    return bChinese ? TEXT("山脚总站") : TEXT("Base station");
}

}
}

void ATianmenGrayboxHUD::DrawHUD()
{
    Super::DrawHUD();
    if (FParse::Param(FCommandLine::Get(), TEXT("TianmenMenu"))) { return; }
    using namespace TianmenDriveHUD;
    const ATianmenGrayboxTruck* Truck = Cast<ATianmenGrayboxTruck>(GetOwningPawn());
    if (!Canvas || !Truck || Canvas->ClipX <= 0 || Canvas->ClipY <= 0) { return; }

    // Match SetupPlayerInputComponent even while waiting for the first simulation frame.
    const EMode Mode = SelectMode(Truck->IsInCabView(), Truck->IsInOverview(),
        FParse::Param(FCommandLine::Get(), TEXT("TianmenDelivery")));
    const auto* Menu = Truck->DeliveryMenu();
    if (Mode == EMode::Cab && !Menu) { return; }
    const bool bMap = Mode == EMode::Overview;
    const auto* Frame = Truck->GetDeliveryFrame();
    const bool bChinese = Truck->RuntimeDashboardFont != nullptr;
    UFont* Font = bChinese ? Truck->RuntimeDashboardFont.Get() : UEngine::GetMediumFont();
    if (!Font) { return; }
    if (Menu && Frame)
    {
        static const TSharedPtr<const FCompositeFont> MenuFont = LoadMenuFont();
        Menu->Draw({Canvas->ClipX, Canvas->ClipY}, *Frame,
            MenuFont.IsValid() && Font->FontCacheType == EFontCacheType::Runtime,
            [&](const FString& Value, double X, double Y, double W, double Points, FLinearColor Color, bool bCenter)
            { Label(*Canvas, *Font, Value, X, Y, W, Points, Color, bCenter, MenuFont); },
            [&](double X, double Y, double W, double H, FLinearColor Color) { DrawRect(Color, X, Y, W, H); });
        return;
    }

    const FRows Rows = Controls(Mode, bChinese, Truck->IsParked(), Frame);
    const FString Alert = ObstacleLabel(Truck->GetObstacle(), bChinese);
    const bool bFooter = Mode == EMode::Delivery || !Alert.IsEmpty();
    const auto Design = PanelDesign(Rows, bChinese, bMap, bFooter);
    const double DesignWidth = Design.X, DesignHeight = Design.Y;
    const auto Panel = FitPanel({Canvas->ClipX, Canvas->ClipY}, Design, bMap);
    const double S = Panel.Scale;
    const FLinearColor Ink(0.88f, 0.95f, 0.98f), Mint(0.25f, 0.90f, 0.78f), Amber(1.0f, 0.72f, 0.25f);
    const FLinearColor Base(0.008f, 0.024f, 0.031f, 0.92f), Rule(0.065f, 0.15f, 0.17f);
    const auto Box = [&](double X, double Y, double W, double H, FLinearColor Color)
    {
        DrawRect(Color, Panel.X + X * S, Panel.Y + Y * S, W * S, H * S);
    };
    const auto Text = [&](const FString& Value, double X, double Y, double W, FLinearColor Color,
        double Points = 12.0, bool bCenter = false)
    {
        Label(*Canvas, *Font, Value, Panel.X + X * S, Panel.Y + Y * S, W * S, Points * S, Color, bCenter);
    };
    Box(0, 0, DesignWidth, DesignHeight, Base);
    Box(0, 0, 3, bMap ? DesignHeight : 44, Mint);
    TianmenCabDisplays::FVehicleView Vehicle;
    Vehicle.ChineseFont = Truck->RuntimeDashboardFont;
    Vehicle.SpeedLimitKmh = Truck->GetThrottleLimitKmh();
    const auto Job = Frame ? TianmenCabDisplays::ApplyDeliveryFrame(*Frame, Vehicle, Truck->GetDeliveryFeedback())
                           : TianmenCabDisplays::FTaskAssignmentView();
    const bool bEvent = Job.Notice != EDriveNotice::None || Job.bLowHealth || Job.bLinkLost || Job.bMayMerge;
    if (bMap && Frame && (Frame->InputBlocked() || bEvent || Job.bMustEnterBay))
    {
        Box(0, DesignHeight + 3, DesignWidth, 36, Job.bLinkLost ? FLinearColor(0.18f, 0.025f, 0.008f) : Base);
        const FString Prefix = bEvent ? Job.Heading(bChinese) + TEXT("    ") : FString();
        Text(Prefix + Job.NextStep, 16, DesignHeight + 21, DesignWidth - 32, Job.NextStepColor(), 14, true);
    }
    if (!bMap)
    {
        if (!Frame)
        {
            Vehicle.SpeedKmh = Truck->GetSpeedKmh();
            Vehicle.bParked = Truck->IsParked();
            Vehicle.bReverse = Truck->SpeedCmPerSecond < -5.0;
        }
        FString Context, Notice = Alert;
        if (Frame)
        {
            Context = bEvent ? Job.Heading(bChinese)
                : FString::Printf(TEXT("%s  %s"), Frame->bPlayerB ? TEXT("B") : TEXT("A"), *Job.TripLabel);
            Notice = Job.ReplacesInstruments() ? Job.NextStep : Job.NextStep + TEXT("    ") + Job.Durability;
            if (!Frame->Peer.IsEmpty() && !Frame->InputBlocked()) { Notice += TEXT("    ") + Job.Teammate; }
        }
        else if (Mode == EMode::Delivery)
        {
            Notice = bChinese ? TEXT("等待车辆数据") : TEXT("Waiting for vehicle data");
        }
        else
        {
            const auto* Game = GetWorld()->GetAuthGameMode<ATianmenGrayboxGameMode>();
            Context = TrialLocation(Game ? Game->GetScenario() : NAME_None, bChinese);
        }
        const FString Limit = Vehicle.SpeedLimitKmh > 0
            ? FString::Printf(TEXT("%s %d"), bChinese ? TEXT("限速") : TEXT("Limit"), Vehicle.SpeedLimitKmh)
            : (bChinese ? TEXT("限速未设") : TEXT("Limit unset"));
        Text(FString::Printf(TEXT("%.1f km/h"), Vehicle.SpeedKmh), 16, 22, 124, Ink, 17);
        Text(TianmenCabDisplays::TaskGearLabel(Vehicle, bChinese), 152, 22, 84, Mint);
        Text(Limit, 250, 22, 100, Vehicle.SpeedLimitKmh > 0 ? Ink : Amber);
        Text(Context, 360, 22, DesignWidth - 376, bEvent ? Job.HeadingColor() : Mint);
        Box(15, 44, DesignWidth - 30, 1, Rule);
        if (bFooter)
        {
            Box(15, DesignHeight - 35, DesignWidth - 30, 1, Rule);
            if (Job.bLinkLost) { Box(0, DesignHeight - 34, DesignWidth, 34, FLinearColor(0.18f, 0.025f, 0.008f)); }
            Text(Notice, 16, DesignHeight - 18, DesignWidth - 32, Frame ? Job.NextStepColor() : Amber, Job.bLinkLost ? 15 : 12);
        }
    }

    double Y = bMap ? DesignHeight / 2 : 49 + RowHeight / 2;
    for (const auto& Row : Rows)
    {
        const double Start = RowStart(bChinese);
        Text(Row.Title, 16, Y, Start - 27, Mint);
        double X = Start;
        for (const auto& Item : Row.Items)
        {
            const double Cap = KeyWidth(Item.Key);
            Box(X, Y - 12, Cap, 25, Rule);
            Box(X + 1, Y - 11, Cap - 2, 22, FLinearColor(0.033f, 0.084f, 0.10f));
            Text(Item.Key, X + 4, Y - 1, Cap - 8, FLinearColor::White, 11, true);
            X += Cap + 6;
            const double Caption = SlotWidth(Item.Action);
            Text(Item.Action, X, Y, Caption, Ink);
            X += Caption + 16;
        }
        Y += RowHeight;
    }

    if (!bMap) { return; }
    const APlayerController* Player = GetOwningPlayerController();
    if (!Player) { return; }
    for (TActorIterator<ATianmenGrayboxTruck> It(GetWorld()); It; ++It)
    {
        FVector2D Pos;
        if (!Player->ProjectWorldLocationToScreen(It->GetActorLocation() + FVector(0, 0, 150), Pos)
            || Pos.X < 8 * S || Pos.X > Canvas->ClipX - 8 * S || Pos.Y < 8 * S || Pos.Y > Canvas->ClipY - 8 * S)
        {
            continue;
        }
        const bool bLocal = *It == Truck;
        const FLinearColor Color = bLocal ? Mint : Amber;
        DrawRect(Base, Pos.X - 7 * S, Pos.Y - 7 * S, 14 * S, 14 * S);
        DrawRect(Color, Pos.X - 4 * S, Pos.Y - 4 * S, 8 * S, 8 * S);
        if (bLocal)
        {
            const double X = Pos.X + 58 * S < Canvas->ClipX ? Pos.X + 10 * S : Pos.X - 56 * S;
            const double CenterY = FMath::Clamp(Pos.Y, Panel.Y + Panel.Height + 14 * S, Canvas->ClipY - 14 * S);
            DrawRect(Base, X, CenterY - 12 * S, 46 * S, 24 * S);
            Label(*Canvas, *Font, bChinese ? TEXT("本车") : TEXT("YOU"), X, CenterY, 46 * S, 11 * S, Color, true);
        }
    }
}

ATianmenGrayboxGameMode::ATianmenGrayboxGameMode()
{
    DefaultPawnClass = ATianmenGrayboxTruck::StaticClass();
    PlayerControllerClass = ATianmenGrayboxPlayerController::StaticClass();
    HUDClass = ATianmenGrayboxHUD::StaticClass();
}

void ATianmenGrayboxGameMode::StartPlay()
{
    Super::StartPlay();
    GetWorldTimerManager().SetTimerForNextTick(this, &ThisClass::InitializeScene);
}

AActor* ATianmenGrayboxGameMode::ChoosePlayerStart_Implementation(AController* Player)
{
    if (ATargetPoint* Marker = FindMarker(TEXT("Start")))
    {
        return Marker;
    }
    UE_LOG(LogTemp, Error, TEXT("Unable to find the graybox Start road marker"));
    return Super::ChoosePlayerStart_Implementation(Player);
}

APawn* ATianmenGrayboxGameMode::SpawnDefaultPawnAtTransform_Implementation(AController* NewPlayer,
    const FTransform& SpawnTransform)
{
    UClass* PawnClass = GetDefaultPawnClassForController(NewPlayer);
    if (PawnClass == nullptr)
    {
        return nullptr;
    }
    FActorSpawnParameters Spawn;
    Spawn.ObjectFlags |= RF_Transient;
    Spawn.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;
    // Start markers are placed on the road surface. Leave clearance until the
    // first runtime road trace aligns both axles of the full-sized truck.
    FTransform Initial = SpawnTransform;
    Initial.AddToTranslation(FVector(0.0, 0.0, 300.0));
    return GetWorld()->SpawnActor<APawn>(PawnClass, Initial, Spawn);
}

void ATianmenGrayboxGameMode::InitializeScene()
{
    const FString Preset = FPlatformMisc::GetEnvironmentVariable(TEXT("ROVER_TIANMEN_PRESET"));
    if (Preset == TEXT("epic") || Preset == TEXT("high") || Preset == TEXT("medium"))
    {
        Scalability::FQualityLevels Quality;
        Quality.SetFromSingleQualityLevel(Preset == TEXT("epic") ? 3 : Preset == TEXT("high") ? 2 : 1);
        Quality.ResolutionQuality = 100.f;
        Scalability::SetQualityLevels(Quality);
        int32 Volume = 100;
        if (LexTryParseString(Volume, *FPlatformMisc::GetEnvironmentVariable(TEXT("ROVER_TIANMEN_VOLUME"))))
        {
            if (FAudioDeviceHandle Audio = GetWorld()->GetAudioDevice())
            {
                Audio->SetTransientPrimaryVolume(FMath::Clamp(Volume, 0, 100) * .01f);
            }
        }
        UE_LOG(LogTemp, Display, TEXT("TIANMEN_PREFERENCES quality=%s volume=%d"), *Preset, Volume);
    }
    APlayerController* Player = GetWorld()->GetFirstPlayerController();
    ATianmenGrayboxTruck* Truck = Player == nullptr ? nullptr : Cast<ATianmenGrayboxTruck>(Player->GetPawn());
    if (Truck == nullptr)
    {
        UE_LOG(LogTemp, Error, TEXT("Graybox player has no truck pawn after scene startup"));
    }
    if (FParse::Param(FCommandLine::Get(), TEXT("TianmenMenu")))
    {
        FString Channel;
        OpenScenario(Truck, TEXT("Start"));
        if (!Truck || !Truck->HasRoadSupport()
            || !FParse::Value(FCommandLine::Get(), TEXT("TianmenSurface="), Channel))
        {
            FPlatformMisc::RequestExitWithStatus(false, 1);
            return;
        }
        Truck->DisableInput(Player);
        Truck->SetActorTickEnabled(false);
        StartTianmenMenuScene(*Truck->Camera, Truck->TwinmotionCargo, Channel);
        return;
    }
    if (FParse::Param(FCommandLine::Get(), TEXT("TianmenDelivery")))
    {
        const auto Trip = FTianmenDeliveryOptions::FromCommandLine();
        const FName Summit(TEXT("Summit"));
        const FName Start = Trip.bPlayerB ? Summit : Trip.OriginMarker();
        const ATargetPoint* Other = FindMarker(Trip.bPlayerB ? Trip.OriginMarker() : Summit);
        OpenScenario(Truck, Start);
        if (Trip.IsValid() && Truck && ActiveScenario == Start && Truck->HasRoadSupport() && Other)
        {
            FActorSpawnParameters Spawn;
            Spawn.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;
            ParkedTruck = GetWorld()->SpawnActor<ATianmenGrayboxTruck>(ATianmenGrayboxTruck::StaticClass(),
                Other->GetActorLocation(), Other->GetActorRotation(), Spawn);
            if (ParkedTruck && Truck->StartDelivery(ParkedTruck, Trip)) { return; }
        }
        UE_LOG(LogTemp, Error, TEXT("TIANMEN_DELIVERY_START_FAILED"));
        FPlatformMisc::RequestExitWithStatus(false, 1);
        return;
    }
    if (FParse::Param(FCommandLine::Get(), TEXT("TianmenBridgeProbe")))
    {
        const bool bPassed = Truck && RunTianmenBridgeProbe(*Truck);
        UE_LOG(LogTemp, Display, TEXT("%s"), bPassed ? TEXT("TIANMEN_BRIDGE_OK") : TEXT("TIANMEN_BRIDGE_FAILED"));
        FPlatformMisc::RequestExitWithStatus(false, bPassed ? 0 : 1);
        return;
    }
    if (FParse::Param(FCommandLine::Get(), TEXT("TianmenGrayboxSmoke")))
    {
        const bool bPassed = Truck != nullptr && RunSmokeTest(Truck);
        UE_LOG(LogTemp, Display, TEXT("%s"), bPassed ? TEXT("TIANMEN_GRAYBOX_SMOKE_OK") : TEXT("TIANMEN_GRAYBOX_SMOKE_FAILED"));
        FPlatformMisc::RequestExitWithStatus(false, bPassed ? 0 : 1);
        return;
    }
    if (TryStartTianmenRenderProbe(*this, Truck, [Truck](FName View)
    {
        if (View == TEXT("Overview") || View == TEXT("OverviewInspect"))
        {
            Truck->ToggleOverview();
            if (View == TEXT("OverviewInspect"))
            {
                Truck->ApplyViewMouseDelta(98.0, 32.0, false, true, Truck->ViewportSize());
                Truck->ZoomOverviewIn();
                Truck->ZoomOverviewIn();
                Truck->ApplyViewMouseDelta(-67.0, -44.0, true, false, Truck->ViewportSize());
            }
            Truck->UpdateCamera(0.0, true);
            return;
        }
        if (View == TEXT("ChaseOrbit") || View == TEXT("TruckFront"))
        {
            if (View == TEXT("TruckFront"))
            {
                Truck->OrbitYawDegrees = 167.0;
                Truck->OrbitElevationOffsetDegrees = -5.0;
            }
            else
            {
                Truck->ApplyViewMouseDelta(-165.0, 36.0, true, false, Truck->ViewportSize());
            }
            Truck->UpdateCamera(0.0, true);
            return;
        }
        if (Truck != nullptr && !Truck->IsInCabView())
        {
            Truck->SwitchView();
        }
        if (View == TEXT("MirrorLeft"))
        {
            Truck->CabLookYawDegrees = -52.0;
            Truck->CabLookPitchDegrees = -13.0;
        }
        else if (View == TEXT("MirrorRight") || View == TEXT("MirrorRightNight") || View == TEXT("MirrorRightShade"))
        {
            Truck->CabLookYawDegrees = 71.0;
            Truck->CabLookPitchDegrees = -5.0;
        }
        else if (View == TEXT("DashboardRight"))
        {
            Truck->CabLookYawDegrees = 35.0;
            Truck->CabLookPitchDegrees = -6.4;
        }
        else if (View.ToString().StartsWith(TEXT("Dashboard")))
        {
            Truck->CabLookYawDegrees = 13.0;
            Truck->CabLookPitchDegrees = -20.0;
        }
        if (View == TEXT("DashboardDrive"))
        {
            Truck->bProbeFreezeMirrors = FParse::Param(FCommandLine::Get(), TEXT("TianmenProbeFreezeMirrors"));
            Truck->bProbeFreezeScreens = FParse::Param(FCommandLine::Get(), TEXT("TianmenProbeFreezeScreens"));
            UE_LOG(LogTemp, Display, TEXT("TIANMEN_DRIVE_PROBE freezeMirrors=%d freezeScreens=%d"),
                int32(Truck->bProbeFreezeMirrors), int32(Truck->bProbeFreezeScreens));
            for (int32 Tap = 0; Tap < 4; ++Tap)
            {
                Truck->SetKeyboardControl(TianmenDrive::KeyboardKey::LeftShift, true, Tap);
                Truck->SetKeyboardControl(TianmenDrive::KeyboardKey::LeftShift, false, Tap + 0.1);
            }
        }
        else if (View == TEXT("DashboardTaskParked") && !Truck->IsParked())
        {
            Truck->SetParkingBrake();
        }
        else if (View == TEXT("DashboardTaskReverse"))
        {
            Truck->SetKeyboardControl(TianmenDrive::KeyboardKey::LeftShift, true, 0.0);
            Truck->SetKeyboardControl(TianmenDrive::KeyboardKey::LeftShift, false, 0.1);
        }
        else if (View == TEXT("DashboardTaskExample"))
        {
            FTimerHandle Timer;
            Truck->GetWorldTimerManager().SetTimer(Timer, FTimerDelegate::CreateWeakLambda(Truck, [Truck]
            {
                TianmenCabDisplays::FVehicleView Vehicle;
                Vehicle.ChineseFont = Truck->RuntimeDashboardFont;
                Vehicle.SpeedLimitKmh = 14;
                const bool bChinese = Vehicle.ChineseFont != nullptr;
                const TianmenCabDisplays::FTaskAssignmentView Sample{
                    bChinese ? TEXT("卸货") : TEXT("UNLOAD"),
                    bChinese ? TEXT("山顶工程站") : TEXT("SUMMIT WORKSITE"),
                    bChinese ? TEXT("满载") : TEXT("LOADED"),
                    bChinese ? TEXT("A 车") : TEXT("TRUCK A"), true};
                TianmenCabDisplays::DrawTask(Truck, Truck->RuntimeTaskTarget, Vehicle, Sample);
            }), 1.0f, false);
        }
        Truck->UpdateCabCamera();
    }))
    {
        return;
    }
    if (Truck != nullptr)
    {
        OpenScenario(Truck, ActiveScenario);
    }
}

ATargetPoint* ATianmenGrayboxGameMode::FindMarker(FName Tag) const
{
    for (TActorIterator<ATargetPoint> Marker(GetWorld()); Marker; ++Marker)
    {
        if (Marker->ActorHasTag(Tag))
        {
            return *Marker;
        }
    }
    return nullptr;
}

bool ATianmenGrayboxGameMode::ParkOtherTruck()
{
    const ATargetPoint* Marker = FindMarker(TEXT("BayParked"));
    if (Marker == nullptr)
    {
        UE_LOG(LogTemp, Error, TEXT("BayParked marker is missing"));
        return false;
    }
    FActorSpawnParameters Spawn;
    Spawn.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;
    ParkedTruck = GetWorld()->SpawnActor<ATianmenGrayboxTruck>(ATianmenGrayboxTruck::StaticClass(),
        Marker->GetActorLocation() + FVector(0.0, 0.0, 190.0), Marker->GetActorRotation(), Spawn);
    if (ParkedTruck != nullptr && ParkedTruck->PlaceOnRoad(Marker->GetActorLocation(), Marker->GetActorRotation().Yaw, true))
    {
        return true;
    }
    UE_LOG(LogTemp, Error, TEXT("Parked truck could not be placed on the bay surface"));
    return false;
}

void ATianmenGrayboxGameMode::OpenScenario(ATianmenGrayboxTruck* PlayerTruck, FName NewScenario)
{
    const FName Tag = NewScenario.IsNone() ? ActiveScenario : NewScenario;
    const ATargetPoint* Marker = FindMarker(Tag);
    if (Marker == nullptr || PlayerTruck == nullptr)
    {
        UE_LOG(LogTemp, Warning, TEXT("Graybox start %s is unavailable"), *Tag.ToString());
        return;
    }
    if (ParkedTruck != nullptr)
    {
        ParkedTruck->Destroy();
        ParkedTruck = nullptr;
    }
    if (PlayerTruck->PlaceOnRoad(Marker->GetActorLocation(), Marker->GetActorRotation().Yaw))
    {
        ActiveScenario = Tag;
        if (Tag == TEXT("BayTest"))
        {
            ParkOtherTruck();
        }
    }
}

bool ATianmenGrayboxGameMode::RunSmokeTest(ATianmenGrayboxTruck* PlayerTruck)
{
    if (!PlayerTruck->VerifyTwinmotionTruck())
    {
        return false;
    }
    const FName Starts[] = {TEXT("Start"), TEXT("Middle"), TEXT("Short"), TEXT("Hairpin"),
        TEXT("BayTest"), TEXT("BayParked"), TEXT("Summit")};
    for (const FName Tag : Starts)
    {
        const ATargetPoint* Marker = FindMarker(Tag);
        const FVector Point = Marker != nullptr ? Marker->GetActorLocation() : FVector::ZeroVector;
        if (Marker == nullptr || !PlayerTruck->PlaceOnRoad(Point, Marker->GetActorRotation().Yaw))
        {
            UE_LOG(LogTemp, Error, TEXT("No supported truck at marker %s at %s"), *Tag.ToString(), *Point.ToCompactString());
            return false;
        }
        const FVector Location = PlayerTruck->GetActorLocation();
        const FRotator Rotation = PlayerTruck->GetActorRotation();
        FString Obstacle;
        if (!PlayerTruck->MoveToRoadPose(FVector2D(Location) + FVector2D(Rotation.Vector()) * 15.0, Rotation.Yaw, Obstacle))
        {
            UE_LOG(LogTemp, Error, TEXT("Truck cannot move from %s: %s"), *Tag.ToString(), *Obstacle);
            return false;
        }
        FString Chainage;
        for (const FName MarkerTag : Marker->Tags)
        {
            const FString MarkerLabel = MarkerTag.ToString();
            if (MarkerLabel.StartsWith(TEXT("Chainage_")))
            {
                Chainage = MarkerLabel.RightChop(9);
                break;
            }
        }
        UE_LOG(LogTemp, Display, TEXT("Supported truck %s (chainage %s m) at %s, pitch %.1f deg"), *Tag.ToString(),
            *Chainage, *Location.ToCompactString(), Rotation.Pitch);
    }
    const bool bPassed = CheckFullThrottle(PlayerTruck) && SweepHairpin(PlayerTruck)
        && ParkOtherTruck() && SweepPastParkedTruck(PlayerTruck)
        && CheckCabView(PlayerTruck) && CheckCameraControls(PlayerTruck)
        && CheckEdgeHandling(PlayerTruck) && CheckTerrainLanding(PlayerTruck);
    if (bPassed && PlayerTruck->TwinmotionVisual != nullptr)
    {
        UE_LOG(LogTemp, Display, TEXT("TIANMEN_TWIN_TRUCK_SMOKE_OK"));
    }
    return bPassed;
}

bool ATianmenGrayboxGameMode::CheckFullThrottle(ATianmenGrayboxTruck* PlayerTruck)
{
    const ATargetPoint* Start = FindMarker(TEXT("Start"));
    if (Start == nullptr)
    {
        return false;
    }
    const FRotator StartYaw(0.0, Start->GetActorRotation().Yaw, 0.0);
    const FVector Right = FRotationMatrix(StartYaw).GetUnitAxis(EAxis::Y);
    // Use the straightest line through the paved approach just before the base station.
    const FVector Approach = Start->GetActorLocation() - StartYaw.Vector() * 1000.0 - Right * 95.0;
    const bool bCheckScreen = FApp::CanEverRender() && PlayerTruck->RuntimeTaskTarget != nullptr;
    const bool bCheckInstrument = PlayerTruck->TwinCabSpeedReadout != nullptr;
    struct FThrottleCase { int32 Limit; int32 ShiftTaps; };
    constexpr FThrottleCase Cases[] = {{14, 2}, {48, 5}};
    for (const FThrottleCase& Example : Cases)
    {
        const int32 Limit = Example.Limit;
        if (!PlayerTruck->PlaceOnRoad(Approach, StartYaw.Yaw + 3.5))
        {
            UE_LOG(LogTemp, Error, TEXT("Full-throttle road probe could not place the truck"));
            return false;
        }
        for (int32 Press = 0; Press < Example.ShiftTaps; ++Press)
        {
            PlayerTruck->SetKeyboardControl(TianmenDrive::KeyboardKey::LeftShift, true, Press);
            PlayerTruck->SetKeyboardControl(TianmenDrive::KeyboardKey::LeftShift, false, Press + 0.1);
        }
        if (PlayerTruck->GetThrottleLimitKmh() != Limit)
        {
            UE_LOG(LogTemp, Error, TEXT("Could not select full-throttle probe limit %d km/h"), Limit);
            return false;
        }
        constexpr double Step = TianmenDrive::FixedStepSeconds;
        int32 ReachedAt = 0;
        for (int32 Index = 1; Index <= 1200; ++Index)
        {
            PlayerTruck->AdvanceDriving(Step, true, false, false);
            const double Speed = PlayerTruck->GetSpeedKmh();
            if (PlayerTruck->RoadAxleSupport != 3 || PlayerTruck->TravelSupport != ETravelSupport::Road
                || Speed > Limit + 0.0001 || !PlayerTruck->Obstacle.IsEmpty())
            {
                UE_LOG(LogTemp, Error, TEXT("Full-throttle road probe stopped at %.2f/%d km/h: %s"), Speed,
                    Limit, *PlayerTruck->Obstacle);
                return false;
            }
            if (bCheckScreen && Speed >= Limit - 0.75)
            {
                PlayerTruck->UpdateRuntimeDashboard(Step);
            }
            if (FMath::IsNearlyEqual(Speed, double(Limit), 0.0001) && ReachedAt == 0)
            {
                ReachedAt = Index;
            }
            if (ReachedAt != 0 && Index == ReachedAt + 12)
            {
                break;
            }
        }
        if (bCheckInstrument)
        {
            PlayerTruck->UpdateTwinSpeedometer();
        }
        const FString ExpectedDecimal = FString::Printf(TEXT("%d.0"), Limit);
        const FString ExpectedScreen = FString::Printf(TEXT("/%s/%d/"), *ExpectedDecimal, Limit);
        if (ReachedAt == 0 || !FMath::IsNearlyEqual(PlayerTruck->GetSpeedKmh(), double(Limit), 0.0001)
            || (bCheckInstrument && PlayerTruck->TwinCabSpeedReadout->Text.ToString() != ExpectedDecimal)
            || (bCheckScreen && !PlayerTruck->RuntimeTaskState.Contains(ExpectedScreen)))
        {
            const FString Instrument = bCheckInstrument ? PlayerTruck->TwinCabSpeedReadout->Text.ToString() : TEXT("n/a");
            UE_LOG(LogTemp, Error, TEXT("Full throttle failed limit/readout: actual %.2f, limit %d, instrument %s, screen %s"),
                PlayerTruck->GetSpeedKmh(), Limit, *Instrument, *PlayerTruck->RuntimeTaskState);
            return false;
        }
        UE_LOG(LogTemp, Display, TEXT("TIANMEN_FULL_THROTTLE_OK limit=%d actual=%.1f seconds=%.3f instrument=%s screen=%s"),
            Limit, PlayerTruck->GetSpeedKmh(), ReachedAt * Step, bCheckInstrument ? TEXT("matched") : TEXT("n/a"),
            bCheckScreen ? TEXT("matched") : TEXT("not rendered"));
    }
    return true;
}

bool ATianmenGrayboxGameMode::SweepPastParkedTruck(ATianmenGrayboxTruck* PlayerTruck)
{
    const ATargetPoint* Entry = FindMarker(TEXT("BayEntry"));
    const ATargetPoint* Midpoint = FindMarker(TEXT("BayPass"));
    const ATargetPoint* Exit = FindMarker(TEXT("BayExit"));
    if (Entry == nullptr || Midpoint == nullptr || Exit == nullptr)
    {
        UE_LOG(LogTemp, Error, TEXT("Bay sweep markers are missing"));
        return false;
    }
    const ATargetPoint* Stations[] = {Entry, Midpoint, Exit};
    return SweepRoadPath(PlayerTruck, Stations, TEXT("bay past parked B"));
}

bool ATianmenGrayboxGameMode::SweepHairpin(ATianmenGrayboxTruck* PlayerTruck)
{
    if (PlayerTruck->TwinmotionVisual == nullptr)
    {
        return true;
    }
    TArray<const ATargetPoint*> Stations;
    for (int32 Index = 1; Index <= 9; ++Index)
    {
        const FName Tag(*FString::Printf(TEXT("HairpinSweep%02d"), Index));
        const ATargetPoint* Point = FindMarker(Tag);
        if (Point == nullptr)
        {
            // Old authoring maps predate the sweep markers.
            if (Index == 1 && !FParse::Param(FCommandLine::Get(), TEXT("TianmenRequireTwinTruck")))
            {
                UE_LOG(LogTemp, Warning, TEXT("Hairpin sweep skipped in an older authoring map"));
                return true;
            }
            UE_LOG(LogTemp, Error, TEXT("Hairpin sweep marker %s is missing"), *Tag.ToString());
            return false;
        }
        Stations.Add(Point);
    }
    return SweepRoadPath(PlayerTruck, Stations, TEXT("hairpin"));
}

bool ATianmenGrayboxGameMode::SweepRoadPath(ATianmenGrayboxTruck* PlayerTruck,
    TConstArrayView<const ATargetPoint*> Stations, const TCHAR* PathName)
{
    const ATargetPoint* Entry = Stations[0];
    if (!PlayerTruck->PlaceOnRoad(Entry->GetActorLocation(), Entry->GetActorRotation().Yaw))
    {
        UE_LOG(LogTemp, Error, TEXT("Cannot place truck at start of %s sweep"), PathName);
        return false;
    }
    double SweepLengthCm = 0.0;
    for (int32 Segment = 0; Segment < Stations.Num() - 1; ++Segment)
    {
        const FVector Start = Stations[Segment]->GetActorLocation();
        const FVector Finish = Stations[Segment + 1]->GetActorLocation();
        const FRotator StartRotation = Stations[Segment]->GetActorRotation();
        const FRotator EndRotation = Stations[Segment + 1]->GetActorRotation();
        const double Length = FVector::Dist2D(Start, Finish);
        const int32 Steps = FMath::Max(1, FMath::CeilToInt(Length / 15.0));
        for (int32 Step = 1; Step <= Steps; ++Step)
        {
            const double T = double(Step) / Steps;
            const FVector Point = FMath::CubicInterp(Start, StartRotation.Vector() * Length,
                Finish, EndRotation.Vector() * Length, T);
            const double Yaw = StartRotation.Yaw + FMath::FindDeltaAngleDegrees(StartRotation.Yaw, EndRotation.Yaw) * T;
            FString Obstacle;
            if (!PlayerTruck->MoveToRoadPose(FVector2D(Point), Yaw, Obstacle))
            {
                UE_LOG(LogTemp, Error, TEXT("%s sweep reached %s at segment %d, step %d/%d: %s"),
                    PathName, *Point.ToCompactString(), Segment, Step, Steps, *Obstacle);
                return false;
            }
        }
        SweepLengthCm += Length;
    }
    UE_LOG(LogTemp, Display, TEXT("Swept real truck body through %.1f m of %s"), SweepLengthCm / 100.0, PathName);
    return true;
}

bool ATianmenGrayboxGameMode::CheckCameraControls(ATianmenGrayboxTruck* PlayerTruck)
{
    const UInputComponent* Input = PlayerTruck->InputComponent;
    const auto Press = [Input](const FKey& Key)
    {
        if (Input == nullptr) { return false; }
        const FInputKeyBinding* Binding = Input->KeyBindings.FindByPredicate([&Key](const FInputKeyBinding& Item)
            { return Item.Chord.Key == Key && Item.KeyEvent == IE_Pressed; });
        if (Binding == nullptr) { return false; }
        Binding->KeyDelegate.Execute(Key);
        return true;
    };
    const FVector2D Size(1920.0, 1080.0);
    const FVector ChaseLocation = PlayerTruck->Camera->GetComponentLocation();
    PlayerTruck->ApplyViewMouseDelta(140.0, 30.0, false, false, Size);
    PlayerTruck->UpdateCamera(0.0, true);
    const bool bIdleStable = PlayerTruck->Camera->GetComponentLocation().Equals(ChaseLocation, 1.0);
    PlayerTruck->ApplyViewMouseDelta(140.0, 30.0, true, false, Size);
    PlayerTruck->UpdateCamera(0.0, true);
    const bool bOrbitApplied = FVector::Dist(PlayerTruck->Camera->GetComponentLocation(), ChaseLocation) > 100.0
        && FMath::Abs(PlayerTruck->OrbitYawDegrees) > 30.0 && PlayerTruck->OrbitElevationOffsetDegrees > 5.0;
    const bool bChaseReset = Press(EKeys::C) && PlayerTruck->OrbitYawDegrees == 0.0
        && PlayerTruck->OrbitElevationOffsetDegrees == 0.0;
    if (!bIdleStable || !bOrbitApplied || !bChaseReset || !Press(EKeys::F) || !PlayerTruck->IsInCabView())
    {
        UE_LOG(LogTemp, Error, TEXT("Camera controls: third-person orbit, C reset or F cab failed"));
        return false;
    }
    PlayerTruck->SetKeyboardControl(TianmenDrive::KeyboardKey::HoldSteering, true, FPlatformTime::Seconds());
    if (!PlayerTruck->ControlKeys.IsHoldingSteering() || !Press(EKeys::V) || !PlayerTruck->IsInOverview()
        || PlayerTruck->IsInCabView() || PlayerTruck->ControlKeys.IsHoldingSteering())
    {
        UE_LOG(LogTemp, Error, TEXT("Camera controls: overview must suspend right-button steering hold and hide the cab"));
        return false;
    }
    auto* Player = Cast<ATianmenGrayboxPlayerController>(PlayerTruck->GetController());
    if (Player == nullptr || !Player->PlayerInput) { return false; }
    Player->InputKey(FInputKeyEventArgs::CreateSimulated(EKeys::RightMouseButton, IE_Pressed, 1.0f));
    const bool bOverviewRightDragIsolated = !PlayerTruck->ControlKeys.IsHoldingSteering();
    Player->InputKey(FInputKeyEventArgs::CreateSimulated(EKeys::RightMouseButton, IE_Released, 0.0f));
    const FBox& Bounds = PlayerTruck->OverviewView.GetMapBounds();
    auto& Overview = PlayerTruck->OverviewView;
    const auto SimulateDrag = [&](const FKey& Button, float X, float Y)
    {
        UPlayerInput* PlayerInput = Player->PlayerInput;
        Player->InputKey(FInputKeyEventArgs::CreateSimulated(Button, IE_Pressed, 1.0f));
        Player->InputKey(FInputKeyEventArgs::CreateSimulated(EKeys::MouseX, IE_Axis, X));
        Player->InputKey(FInputKeyEventArgs::CreateSimulated(EKeys::MouseY, IE_Axis, Y));
        PlayerInput->ProcessInputStack({}, 1.0f / 60.0f, false);
        const bool bRawInputReceived = PlayerInput->GetRawKeyValue(EKeys::MouseX) == X
            && PlayerInput->GetRawKeyValue(EKeys::MouseY) == Y;
        PlayerTruck->ApplyViewMouseInput(*Player, Size);
        Player->InputKey(FInputKeyEventArgs::CreateSimulated(Button, IE_Released, 0.0f));
        PlayerInput->ProcessInputStack({}, 1.0f / 60.0f, false);
        return bRawInputReceived;
    };
    const TianmenOverview::FViewPose Initial = Overview.GetPose(Size);
    TianmenOverview::FView Expected = Overview;
    Expected.Pan(120.0, -40.0, Size);
    const bool bPanInput = SimulateDrag(EKeys::LeftMouseButton, 120.0f, 40.0f);
    const TianmenOverview::FViewPose Panned = Overview.GetPose(Size);
    const bool bPanMatched = Panned.Location.Equals(Expected.GetPose(Size).Location, 0.1);
    Expected.Rotate(110.0, 34.0);
    const bool bRotateInput = SimulateDrag(EKeys::RightMouseButton, 110.0f, -34.0f);
    const TianmenOverview::FViewPose Rotated = Overview.GetPose(Size);
    const bool bRotateMatched = Rotated.Rotation.Equals(Expected.GetPose(Size).Rotation, 0.01);
    if (!Press(EKeys::MouseScrollUp)) { return false; }
    const double ZoomFov = Overview.GetPose(Size).FieldOfView;
    if (!Press(EKeys::C)) { return false; }
    const TianmenOverview::FViewPose Reset = Overview.GetPose(Size);
    if (!bOverviewRightDragIsolated || Bounds.GetSize().GetMax() < 90000.0
        || !bPanInput || !bPanMatched || !bRotateInput || !bRotateMatched
        || FVector::Dist2D(Panned.Location, Initial.Location) < 1000.0
        || !Panned.Rotation.Equals(Initial.Rotation, 0.01) || Rotated.Rotation.Equals(Panned.Rotation, 3.0)
        || ZoomFov >= Rotated.FieldOfView || !Reset.Rotation.Equals(Initial.Rotation, 0.01)
        || !Reset.Location.Equals(Initial.Location, 0.1) || !Press(EKeys::V) || !PlayerTruck->IsInCabView()
        || !Press(EKeys::F) || PlayerTruck->IsInCabView() || PlayerTruck->IsInOverview())
    {
        UE_LOG(LogTemp, Error, TEXT("Camera controls: full route framing, pan, rotation, zoom, reset or cab return failed"));
        return false;
    }
    Player->InputKey(FInputKeyEventArgs::CreateSimulated(EKeys::RightMouseButton, IE_Pressed, 1.0f));
    const bool bChaseHoldEngaged = PlayerTruck->ControlKeys.IsHoldingSteering();
    Player->InputKey(FInputKeyEventArgs::CreateSimulated(EKeys::RightMouseButton, IE_Released, 0.0f));
    if (!bChaseHoldEngaged || PlayerTruck->ControlKeys.IsHoldingSteering())
    {
        UE_LOG(LogTemp, Error, TEXT("Camera controls: steering hold must resume after returning from overview"));
        return false;
    }
    UE_LOG(LogTemp, Display, TEXT("TIANMEN_CAMERA_CONTROLS_OK F=cab/chase V=overview/return raw-drag=orbit/pan zoom/reset"));
    return true;
}

bool ATianmenGrayboxGameMode::CheckCabView(ATianmenGrayboxTruck* PlayerTruck)
{
    PlayerTruck->SwitchView();
    const FVector Eye = PlayerTruck->GetActorTransform().InverseTransformPosition(PlayerTruck->Camera->GetComponentLocation());
    const bool bTwin = PlayerTruck->TwinmotionBody != nullptr;
    const bool bOriginalTwinCab = bTwin && !PlayerTruck->bTwinCabLayoutPreview;
    const auto& Captures = PlayerTruck->CabMirrorCaptures;
    const auto& Screens = PlayerTruck->CabMirrorScreens;
    const auto& Lenses = PlayerTruck->TwinMirrorLenses;
    const int32 ActiveMirrorCount = bTwin ? 4 : 2;
    bool bMirrorsReady = Captures.Num() == 4 && Lenses.Num() == 4 && Screens.Num() == 2;
    TSet<const UTextureRenderTarget2D*> MirrorTargets;
    for (int32 Index = 0; bMirrorsReady && Index < Captures.Num(); ++Index)
    {
        const auto* Capture = Captures[Index].Get();
        const auto* Lens = Lenses[Index].Get();
        if (Capture == nullptr || Lens == nullptr || !Capture->IsRegistered() || !Lens->IsRegistered()
            || Lens->IsVisible() != bTwin || (Screens.IsValidIndex(Index) && Screens[Index]->IsVisible() == bTwin))
        {
            bMirrorsReady = false;
            break;
        }
        if (bTwin)
        {
            const FVector Facing = Capture->GetRelativeRotation().Vector();
            const FProcMeshSection* Section = Lenses[Index]->GetProcMeshSection(0);
            const double Side = Index % 2 == 0 ? -1.0 : 1.0;
            bMirrorsReady = Section != nullptr && Section->ProcIndexBuffer.Num() >= 48
                && Capture->bUseCustomProjectionMatrix && Facing.X < -0.8 && Facing.Y * Side > 0.0 && Facing.Z < 0.0;
        }
        if (Capture->TextureTarget != nullptr)
        {
            bMirrorsReady &= !MirrorTargets.Contains(Capture->TextureTarget);
            MirrorTargets.Add(Capture->TextureTarget);
        }
    }
    const bool bRuntimeCab = bOriginalTwinCab && PlayerTruck->RuntimeDashboardRoot != nullptr;
    const bool bCabDisplaysReady = bRuntimeCab
        ? PlayerTruck->RuntimeDashboardRoot->IsVisible() && PlayerTruck->RuntimeNavigationHinge->IsVisible()
            && PlayerTruck->TwinmotionBody->GetStaticMesh() == PlayerTruck->DashboardTwinBodyMesh
            && PlayerTruck->TwinCabSpeedNeedle->IsVisible() && PlayerTruck->TwinCabAngleReadout->IsVisible()
            && (!FApp::CanEverRender() || (PlayerTruck->RuntimeTaskTarget && PlayerTruck->RuntimeNavigationTarget))
        : bOriginalTwinCab
        ? PlayerTruck->TwinmotionBody->IsVisible() && PlayerTruck->TwinmotionSteeringWheel->IsVisible()
            && !PlayerTruck->CabRoot->IsVisible() && !PlayerTruck->TwinCabReadingLight->IsVisible()
            && !PlayerTruck->CabSpeed->IsVisible() && !PlayerTruck->CabTerminalScreen->IsVisible()
        : PlayerTruck->CabSpeed->IsVisible() && PlayerTruck->CabStatus->IsVisible();
    const bool bCabReady = PlayerTruck->IsInCabView() && Eye.X >= 285.0 && Eye.Y < -45.0 && bCabDisplaysReady
        && bMirrorsReady && (!FApp::CanEverRender() || MirrorTargets.Num() == ActiveMirrorCount);
    if (bCabReady && bRuntimeCab)
    {
        const auto DialMatchesMark = [](const USceneComponent* Dial, const USceneComponent* Needle, FName MarkName)
        {
            const FVector NeedleDirection = Needle->GetRelativeRotation().RotateVector(FVector::UpVector);
            for (const USceneComponent* Mark : Dial->GetAttachChildren())
            {
                if (Mark->GetFName() == MarkName)
                {
                    const FVector MarkDirection = Mark->GetRelativeRotation().RotateVector(FVector::UpVector);
                    return FVector::DotProduct(NeedleDirection, MarkDirection) > 0.999;
                }
            }
            return false;
        };
        const double PreviousSpeed = PlayerTruck->SpeedCmPerSecond;
        const double PreviousSteering = PlayerTruck->Steering;
        bool bDialsMatch = true;
        for (const double Speed : {0.0, 24.0, 48.0})
        {
            PlayerTruck->SpeedCmPerSecond = Speed / 0.036;
            PlayerTruck->UpdateRuntimeDashboard(0.0);
            const FName Mark(*FString::Printf(TEXT("TwinSpeedometer_Tick%d"), int32(Speed / 4.0)));
            bDialsMatch &= DialMatchesMark(PlayerTruck->TwinCabDial, PlayerTruck->TwinCabSpeedNeedle, Mark);
        }
        for (const double Turn : {-1.0, 0.0, 1.0})
        {
            PlayerTruck->Steering = Turn;
            PlayerTruck->UpdateRuntimeDashboard(0.0);
            const FName Mark(*FString::Printf(TEXT("TwinSteeringDial_Tick%d"), int32((Turn + 1.0) * 6.0)));
            bDialsMatch &= DialMatchesMark(PlayerTruck->TwinCabAngleDial, PlayerTruck->TwinCabAngleNeedle, Mark);
        }
        PlayerTruck->SpeedCmPerSecond = PreviousSpeed;
        PlayerTruck->Steering = PreviousSteering;
        PlayerTruck->UpdateRuntimeDashboard(0.0);
        if (!bDialsMatch)
        {
            UE_LOG(LogTemp, Error, TEXT("Cab instrument needles do not match the marked speed and steering positions"));
            return false;
        }
        UE_LOG(LogTemp, Display, TEXT("TIANMEN_CAB_DIALS_OK km/h=0/24/48 steering=left/center/right"));

        PlayerTruck->ToggleNavigationFold();
        PlayerTruck->UpdateRuntimeDashboard(0.5);
        const bool bFolded = FMath::IsNearlyEqual(PlayerTruck->RuntimeNavigationPitch, -90.0, 0.01);
        PlayerTruck->ToggleNavigationFold();
        PlayerTruck->UpdateRuntimeDashboard(0.5);
        if (!bFolded || !FMath::IsNearlyEqual(PlayerTruck->RuntimeNavigationPitch, -16.0, 0.01))
        {
            UE_LOG(LogTemp, Error, TEXT("Runtime navigation display did not fold and reopen"));
            return false;
        }
        UE_LOG(LogTemp, Display, TEXT("Runtime cab verified: fitted dashboard, four mirrors and navigation fold"));
    }
    else if (bCabReady && bOriginalTwinCab)
    {
        UE_LOG(LogTemp, Display, TEXT("Original Twin cab verified: stock interior, four fitted lenses and rear-facing optics"));
    }
    else if (bCabReady && bTwin)
    {
        if (!PlayerTruck->TwinCabSpeedNeedle->IsVisible() || !PlayerTruck->CabTerminalScreen->IsVisible()
            || !PlayerTruck->CabTerminalState->IsVisible() || !PlayerTruck->TwinCabAngleReadout->IsVisible())
        {
            UE_LOG(LogTemp, Error, TEXT("Twinmotion cab dial or terminal did not appear"));
            return false;
        }
        const double PreviousSpeed = PlayerTruck->SpeedCmPerSecond;
        PlayerTruck->SpeedCmPerSecond = 0.0;
        PlayerTruck->UpdateCab(0.0);
        const FQuat AtRest = PlayerTruck->TwinCabSpeedNeedle->GetRelativeRotation().Quaternion();
        PlayerTruck->SpeedCmPerSecond = 500.0;
        PlayerTruck->UpdateCab(0.0);
        const bool bReadoutResponds = PlayerTruck->CabSpeed->Text.ToString() == TEXT("18.0 km/h")
            && !PlayerTruck->TwinCabSpeedNeedle->GetRelativeRotation().Quaternion().Equals(AtRest, 0.01);
        PlayerTruck->SpeedCmPerSecond = PreviousSpeed;
        PlayerTruck->UpdateCab(0.0);
        if (!bReadoutResponds)
        {
            UE_LOG(LogTemp, Error, TEXT("Twinmotion cab speed readouts did not respond to vehicle speed"));
            return false;
        }
        const double PreviousSteering = PlayerTruck->Steering;
        const auto GetDialText = [PlayerTruck](double Input)
        {
            PlayerTruck->Steering = Input;
            PlayerTruck->UpdateCab(0.0);
            return PlayerTruck->TwinCabAngleReadout->Text.ToString();
        };
        const bool bSignedDial = GetDialText(-0.75) == TEXT("-540\u00b0")
            && GetDialText(0.75) == TEXT("+540\u00b0") && GetDialText(0.0) == TEXT("0\u00b0");
        GetDialText(PreviousSteering);
        if (!bSignedDial)
        {
            UE_LOG(LogTemp, Error, TEXT("Twinmotion cab signed multi-turn steering readout failed"));
            return false;
        }
        UE_LOG(LogTemp, Display, TEXT("Twinmotion cab displays verified: 18 km/h, -540, +540, 0 degrees; four fitted lenses"));
    }
    const FQuat VehicleInverse = PlayerTruck->GetActorQuat().Inverse();
    const FRotator Ahead = (VehicleInverse * PlayerTruck->Camera->GetComponentQuat()).Rotator();
    const double Steering = PlayerTruck->ControlKeys.GetSteering();
    PlayerTruck->ApplyCabMouseDelta(120.0, 40.0);
    PlayerTruck->UpdateCamera(0.0, true);
    const FRotator Turned = (VehicleInverse * PlayerTruck->Camera->GetComponentQuat()).Rotator();
    PlayerTruck->RecenterCabLook();
    PlayerTruck->UpdateCamera(0.0, true);
    const FRotator Centered = (VehicleInverse * PlayerTruck->Camera->GetComponentQuat()).Rotator();
    const bool bLookWorks = FMath::FindDeltaAngleDegrees(Ahead.Yaw, Turned.Yaw) >= 15.0
        && Turned.Pitch - Ahead.Pitch >= 4.0 && Centered.Equals(Ahead, 0.1)
        && Steering == PlayerTruck->ControlKeys.GetSteering();
    PlayerTruck->SwitchView();
    if (!bCabReady || !bLookWorks || PlayerTruck->IsInCabView())
    {
        UE_LOG(LogTemp, Error, TEXT("Cab layout or mouse look invalid: %s, yaw %.1f to %.1f, pitch %.1f to %.1f"),
            *Eye.ToCompactString(), Ahead.Yaw, Turned.Yaw, Ahead.Pitch, Turned.Pitch);
        return false;
    }
    UE_LOG(LogTemp, Display, TEXT("Cab layout and independent head look verified at %s"), *Eye.ToCompactString());
    return true;
}

bool ATianmenGrayboxGameMode::CheckEdgeHandling(ATianmenGrayboxTruck* PlayerTruck)
{
    const ATargetPoint* Guardrail = FindMarker(TEXT("GuardrailTest"));
    const ATargetPoint* ValleyEdge = FindMarker(TEXT("ValleyEdgeTest"));
    auto TryApproach = [PlayerTruck](const ATargetPoint* Marker, double SpeedCmPerSecond, bool bGuarded, double& Outcome)
    {
        if (Marker == nullptr || !PlayerTruck->PlaceOnRoad(Marker->GetActorLocation(), Marker->GetActorRotation().Yaw))
        {
            UE_LOG(LogTemp, Error, TEXT("Edge approach is missing or lacks axle support"));
            return false;
        }
        constexpr double Step = TianmenDrive::FixedStepSeconds;
        const double Yaw = Marker->GetActorRotation().Yaw;
        const FVector2D Direction = FVector2D(FRotator(0.0, Yaw, 0.0).Vector());
        const FVector Start = PlayerTruck->GetActorLocation();
        bool bLeftRoad = false;
        bool bFrontDippedOnRearAxle = false;
        double LastBothAxlesPitch = PlayerTruck->GetActorRotation().Pitch;
        PlayerTruck->SpeedCmPerSecond = SpeedCmPerSecond;
        // On a diagonal exit the body can still rest on the deck after its center has cleared the edge.
        const int32 Steps = FMath::CeilToInt((bGuarded ? 4.0 : 8.0) / Step);
        for (int32 Index = 0; Index < Steps; ++Index)
        {
            if (!PlayerTruck->AdvanceOffRoad(Step))
            {
                const FVector2D Next = FVector2D(PlayerTruck->GetActorLocation()) + Direction * (SpeedCmPerSecond * Step);
                PlayerTruck->AdvanceTravel(Next, Yaw, SpeedCmPerSecond, Step);
            }
            const double Pitch = PlayerTruck->GetActorRotation().Pitch;
            if (PlayerTruck->RoadAxleSupport == 3 && !PlayerTruck->IsAirborne())
            {
                LastBothAxlesPitch = Pitch;
            }
            if (PlayerTruck->RoadAxleSupport == 2 && PlayerTruck->IsPartlySupported() && !PlayerTruck->IsAirborne())
            {
                bFrontDippedOnRearAxle |= Pitch < LastBothAxlesPitch - 0.35;
            }
            bLeftRoad |= PlayerTruck->IsSlopeOrFalling();
            if (bGuarded && PlayerTruck->GetImpactStrength() > 0.0 && !bLeftRoad)
            {
                Outcome = PlayerTruck->GetImpactStrength();
                return PlayerTruck->GetObstacle().Contains(TEXT("Guardrail"));
            }
            const double Drop = Start.Z - PlayerTruck->GetActorLocation().Z;
            if (!bGuarded && bLeftRoad && Drop > 90.0)
            {
                Outcome = Drop;
                if (!bFrontDippedOnRearAxle)
                {
                    UE_LOG(LogTemp, Error, TEXT("Valley exit did not dip at the front while the rear axle was supported"));
                }
                return bFrontDippedOnRearAxle;
            }
        }
        UE_LOG(LogTemp, Error, TEXT("Edge approach failed (guarded %d, left road %d): %.1f cm travelled, drop %.1f cm, %s"),
            bGuarded, bLeftRoad, FVector::Dist(Start, PlayerTruck->GetActorLocation()),
            Start.Z - PlayerTruck->GetActorLocation().Z, *PlayerTruck->GetObstacle());
        return false;
    };

    double LightImpact = 0.0;
    double HeavyImpact = 0.0;
    double ValleyDrop = 0.0;
    if (!TryApproach(Guardrail, 275.0, true, LightImpact)
        || !TryApproach(Guardrail, 700.0, true, HeavyImpact)
        || HeavyImpact <= LightImpact || !TryApproach(ValleyEdge, 420.0, false, ValleyDrop))
    {
        UE_LOG(LogTemp, Error, TEXT("Edge handling failed: impact %.2f / %.2f, valley drop %.1f cm"),
            LightImpact, HeavyImpact, ValleyDrop);
        return false;
    }
    UE_LOG(LogTemp, Display, TEXT("Edge handling verified: guardrail impact %.2f / %.2f, unguarded descent %.1f cm"),
        LightImpact, HeavyImpact, ValleyDrop);
    return true;
}

bool ATianmenGrayboxGameMode::CheckTerrainLanding(ATianmenGrayboxTruck* PlayerTruck)
{
    const ATargetPoint* Hairpin = FindMarker(TEXT("Hairpin"));
    if (Hairpin == nullptr)
    {
        return false;
    }
    const FVector Road = Hairpin->GetActorLocation();
    const FRotator Heading(0.0, Hairpin->GetActorRotation().Yaw, 0.0);
    const FVector TowardBank = -FRotationMatrix(Heading).GetUnitAxis(EAxis::Y);
    FCollisionQueryParams Query(SCENE_QUERY_STAT(TianmenSlopeSmoke), true, PlayerTruck);
    const FName GroundSupport(TEXT("GroundSupport"));
    FHitResult Ground;
    bool bFoundBank = false;
    for (const double Offset : {900.0, 1300.0, 1700.0, 2300.0, 3000.0})
    {
        const FVector Sample = Road + TowardBank * Offset;
        if (GetWorld()->LineTraceSingleByChannel(Ground, Sample + FVector::UpVector * 3500.0,
                Sample - FVector::UpVector * 6000.0, ECC_Visibility, Query)
            && Ground.GetActor() != nullptr && Ground.GetActor()->ActorHasTag(GroundSupport)
            && Ground.ImpactNormal.Z >= 0.50 && Ground.ImpactNormal.Z <= 0.97)
        {
            bFoundBank = true;
            break;
        }
    }
    if (!bFoundBank)
    {
        UE_LOG(LogTemp, Error, TEXT("Could not find an inboard terrain landing face near the hairpin"));
        return false;
    }

    const FVector Start = Ground.ImpactPoint + FVector::UpVector * 620.0;
    PlayerTruck->SetActorLocationAndRotation(Start, Heading, false, nullptr, ETeleportType::TeleportPhysics);
    PlayerTruck->ResetTravel();
    PlayerTruck->TravelSupport = ETravelSupport::Airborne;
    PlayerTruck->DepartureHeightCm = Start.Z;
    constexpr double Step = TianmenDrive::FixedStepSeconds;
    for (int32 Index = 0; Index < FMath::CeilToInt(2.0 / Step); ++Index)
    {
        PlayerTruck->AdvanceOffRoad(Step);
        if (PlayerTruck->GetActorLocation().Z < Ground.ImpactPoint.Z - 60.0)
        {
            UE_LOG(LogTemp, Error, TEXT("Truck penetrated the inboard landing face"));
            return false;
        }
        if (PlayerTruck->IsOnTerrainSupport() || PlayerTruck->TravelSupport == ETravelSupport::Stopped)
        {
            const double VerticalSpeed = PlayerTruck->OffRoadVelocity.Z;
            if (Ground.ImpactPoint.Z + 450.0 < PlayerTruck->GetActorLocation().Z || FMath::Abs(VerticalSpeed) > 300.0)
            {
                UE_LOG(LogTemp, Error, TEXT("Inboard landing did not settle, vertical speed %.1f cm/s, height %.1f cm"),
                    VerticalSpeed, PlayerTruck->GetActorLocation().Z - Ground.ImpactPoint.Z);
                return false;
            }
            for (int32 ContactStep = 0; ContactStep < FMath::CeilToInt(0.25 / Step); ++ContactStep)
            {
                PlayerTruck->AdvanceOffRoad(Step);
                if (PlayerTruck->IsAirborne() || PlayerTruck->GetActorLocation().Z < Ground.ImpactPoint.Z - 60.0)
                {
                    UE_LOG(LogTemp, Error, TEXT("Inboard terrain contact was lost after landing"));
                    return false;
                }
            }
            UE_LOG(LogTemp, Display, TEXT("Inboard terrain contact verified at %s, terrain normal Z %.2f"),
                *Ground.ImpactPoint.ToCompactString(), Ground.ImpactNormal.Z);
            return true;
        }
    }
    UE_LOG(LogTemp, Error, TEXT("Truck did not settle on the inboard terrain landing face: %s"), *PlayerTruck->GetObstacle());
    return false;
}
