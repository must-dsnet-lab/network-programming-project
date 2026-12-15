#include "TianmenGrayboxTruck.h"

#include "Components/SpotLightComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Components/TextRenderComponent.h"
#include "Engine/Font.h"
#include "Engine/StaticMesh.h"
#include "Engine/TextureRenderTarget2D.h"
#include "EngineUtils.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "Math/RotationMatrix.h"
#include "Misc/App.h"
#include "Misc/CommandLine.h"
#include "Misc/PackageName.h"
#include "Misc/Parse.h"
#include "TianmenCabDial.h"
#include "TianmenCabDisplays.h"
#include "TianmenDeliveryLink.h"
#include "TianmenGrayboxGameMode.h"

namespace
{
constexpr TCHAR DashboardFolder[] = TEXT("/Game/Tianmen/Cab/RuntimeDashboard/StaticMeshes");
constexpr double FoldedPitch = -90.0;
constexpr double OpenPitch = -16.0;
constexpr double RuntimeDialScale = 0.97;
constexpr double MapRefreshSeconds = 0.08;
constexpr double MapMovementThresholdCm = 14.0;
constexpr double MapHeadingThresholdDegrees = 0.25;

UStaticMesh* DashboardMesh(const TCHAR* Name)
{
    return LoadObject<UStaticMesh>(nullptr, *FString::Printf(TEXT("%s/%s.%s"), DashboardFolder, Name, Name));
}

FString SceneLabel(const FName Scenario, bool bChinese)
{
    if (Scenario == TEXT("Hairpin")) { return bChinese ? TEXT("发卡弯") : TEXT("HAIRPIN"); }
    if (Scenario == TEXT("Summit")) { return bChinese ? TEXT("山顶工程站") : TEXT("SUMMIT"); }
    if (Scenario == TEXT("Short")) { return bChinese ? TEXT("上段补给站") : TEXT("UPPER SUPPLY"); }
    if (Scenario == TEXT("Middle")) { return bChinese ? TEXT("山腰转运站") : TEXT("MID STATION"); }
    if (Scenario == TEXT("BayTest")) { return bChinese ? TEXT("会车湾") : TEXT("PASSING BAY"); }
    if (Scenario == TEXT("GuardrailTest")) { return bChinese ? TEXT("护栏测试") : TEXT("GUARDRAIL"); }
    if (Scenario == TEXT("ValleyEdgeTest")) { return bChinese ? TEXT("临崖测试") : TEXT("VALLEY EDGE"); }
    return bChinese ? TEXT("山脚总站") : TEXT("BASE STATION");
}
}

void ATianmenGrayboxTruck::CreateRuntimeDashboard()
{
    struct FPanelMount
    {
        const TCHAR* Name;
        FVector Location;
        FRotator Rotation = FRotator::ZeroRotator;
        FVector Scale = FVector::OneVector;
    };
    constexpr double NavigationBaseHeightCm = 17.31;
    const FVector TaskScreenLocation(387.38, 14.28, -0.72);
    const FRotator TaskScreenRotation(-29.74, 8.85, 5.05);
    const FVector TaskScreenScale(1.0, 1.08, 1.38);
    const FVector NavigationScreenScale(1.0, 1.0, 1.09);
    // CabLayoutReview measures X from 392 cm ahead of the chassis origin.
    const FPanelMount PanelMounts[] = {
        {TEXT("RebuiltUpperDeck"), FVector(404.0, 0.0, 11.0), FRotator(28.0, 0.0, 0.0), FVector(0.345, 1.0, 1.0)},
        {TEXT("RebuiltControlSlope"), FVector(387.992396, 0.0, 11.323315)},
        {TEXT("RebuiltLowerFascia"), FVector(377.314463, 0.0, -16.615699)},
        {TEXT("RebuiltWindshieldCowl"), FVector(392.0, 0.0, 0.0)},
        {TEXT("RebuiltWindshieldSeal"), FVector(392.0, 0.0, 0.0)},
        {TEXT("RuntimeTaskBezel"), TaskScreenLocation, TaskScreenRotation, TaskScreenScale},
        {TEXT("RuntimeTaskDisplay"), TaskScreenLocation, TaskScreenRotation, TaskScreenScale},
        {TEXT("RuntimeNavigationCassette"), FVector(401.598610, 12.259377, NavigationBaseHeightCm), FRotator(0.0, 18.400998, 0.0)},
        {TEXT("RuntimeNavigationShell"), FVector::ZeroVector, FRotator::ZeroRotator, NavigationScreenScale},
        {TEXT("RuntimeNavigationDisplay"), FVector::ZeroVector, FRotator::ZeroRotator, NavigationScreenScale},
    };
    if (!FPackageName::DoesPackageExist(FString(DashboardFolder) / TEXT("RuntimeBodyWithoutDash")))
    {
        return;
    }
    auto* BodyWithoutDash = DashboardMesh(TEXT("RuntimeBodyWithoutDash"));
    auto* BodyWithAdjustedMirrors = FPackageName::DoesPackageExist(
        FString(DashboardFolder) / TEXT("RuntimeBodyWithAdjustedMirrors"))
        ? DashboardMesh(TEXT("RuntimeBodyWithAdjustedMirrors")) : nullptr;
    UStaticMesh* Body = TwinmotionBody->GetStaticMesh();
    if (!BodyWithoutDash || !Body || BodyWithoutDash->GetStaticMaterials().Num() != Body->GetStaticMaterials().Num()
        || (BodyWithAdjustedMirrors && BodyWithAdjustedMirrors->GetStaticMaterials().Num() != Body->GetStaticMaterials().Num()))
    {
        UE_LOG(LogTemp, Error, TEXT("Runtime dashboard donor mesh does not preserve native material slots"));
        return;
    }
    for (int32 Index = 0; Index < Body->GetStaticMaterials().Num(); ++Index)
    {
        const FName Slot = Body->GetStaticMaterials()[Index].MaterialSlotName;
        if (BodyWithoutDash->GetMaterialIndex(Slot) == INDEX_NONE
            || (BodyWithAdjustedMirrors && BodyWithAdjustedMirrors->GetMaterialIndex(Slot) == INDEX_NONE))
        {
            UE_LOG(LogTemp, Error, TEXT("Runtime dashboard donor mesh is missing slot %s"), *Slot.ToString());
            return;
        }
        OriginalTwinBodyMaterials.Add(Slot, TwinmotionBody->GetMaterial(Index));
    }
    TArray<UStaticMesh*> Meshes;
    for (const FPanelMount& Mount : PanelMounts)
    {
        auto* Mesh = DashboardMesh(Mount.Name);
        if (!Mesh)
        {
            UE_LOG(LogTemp, Error, TEXT("Runtime dashboard is missing mesh %s"), Mount.Name);
            return;
        }
        Meshes.Add(Mesh);
    }
    OriginalTwinBodyMesh = BodyWithAdjustedMirrors ? BodyWithAdjustedMirrors : Body;
    DashboardTwinBodyMesh = BodyWithoutDash;
    bRuntimeMirrorsAdjusted = BodyWithAdjustedMirrors != nullptr;
    auto* Dashboard = NewObject<USceneComponent>(this, TEXT("RuntimeCabDashboard"));
    Dashboard->SetupAttachment(GetRootComponent());
    Dashboard->RegisterComponent();
    RuntimeDashboardRoot = Dashboard;
    auto* Hinge = NewObject<USceneComponent>(this, TEXT("RuntimeNavigationHinge"));
    Hinge->SetupAttachment(Dashboard);
    Hinge->SetRelativeLocationAndRotation(PanelMounts[7].Location + FVector(0.0, 0.0, 0.92),
        FRotator(OpenPitch, 18.400998, 0.0));
    Hinge->RegisterComponent();
    RuntimeNavigationHinge = Hinge;

    for (int32 Index = 0; Index < Meshes.Num(); ++Index)
    {
        const FPanelMount& Mount = PanelMounts[Index];
        auto* Part = NewObject<UStaticMeshComponent>(this, FName(Mount.Name));
        Part->SetupAttachment(Index >= 8 ? Hinge : Dashboard);
        Part->SetRelativeLocationAndRotation(Mount.Location, Mount.Rotation);
        Part->SetRelativeScale3D(Mount.Scale);
        Part->SetStaticMesh(Meshes[Index]);
        Part->SetCollisionEnabled(ECollisionEnabled::NoCollision);
        Part->SetGenerateOverlapEvents(false);
        Part->SetLightingChannels(true, true, false);
        Part->SetOnlyOwnerSee(true);
        Part->SetCastShadow(false);
        Part->RegisterComponent();
        if (Index == 6) { RuntimeTaskScreen = Part; }
        if (Index == 9) { RuntimeNavigationScreen = Part; }
    }

    const FVector DialNormal(-0.901523, 0.0, 0.432731);
    const FRotator DialRotation = FRotationMatrix::MakeFromXZ(DialNormal, FVector::UpVector).Rotator();
    TwinCabDial->SetRelativeLocationAndRotation(FVector(401.508848, -64.0, 15.773965), DialRotation);
    TwinCabAngleDial->SetRelativeLocationAndRotation(FVector(401.508848, -44.0, 15.773965), DialRotation);
    auto* ControlsMaterial = LoadObject<UMaterialInterface>(nullptr, TEXT("/Game/Tianmen/Cab/M_TwinCabControls.M_TwinCabControls"));
    for (USceneComponent* Dial : {TwinCabDial.Get(), TwinCabAngleDial.Get()})
    {
        Dial->SetRelativeScale3D(FVector(RuntimeDialScale));
        TArray<USceneComponent*> Parts;
        Dial->GetChildrenComponents(true, Parts);
        for (USceneComponent* Part : Parts)
        {
            auto* Mesh = Cast<UStaticMeshComponent>(Part);
            if (!Mesh) { continue; }
            Mesh->SetLightingChannels(true, true, false);
            if (ControlsMaterial && FApp::CanEverRender())
            {
                auto* Finish = UMaterialInstanceDynamic::Create(ControlsMaterial, this);
                const bool bNeedle = Mesh->ComponentHasTag(TEXT("TwinCabNeedle"));
                const bool bMark = Mesh->ComponentHasTag(TEXT("TwinCabMark"));
                const bool bEdge = Mesh->ComponentHasTag(TEXT("TwinCabEdge"));
                Finish->SetVectorParameterValue(TEXT("Color"), bNeedle ? FLinearColor(0.86, 0.11, 0.03)
                    : bMark ? FLinearColor(0.65, 0.70, 0.73)
                    : bEdge ? FLinearColor(0.16, 0.18, 0.20) : FLinearColor(0.016, 0.022, 0.030));
                Finish->SetScalarParameterValue(TEXT("Roughness"), bEdge ? 0.37f : 0.58f);
                Finish->SetScalarParameterValue(TEXT("Metallic"), bEdge ? 0.42f : 0.0f);
                Finish->SetScalarParameterValue(TEXT("Backlight"), bMark || bNeedle ? 0.16f : 0.0f);
                Mesh->SetMaterial(0, Finish);
            }
        }
    }
    const FVector LampPosition(315.0, -7.0, 65.0);
    TwinCabReadingLight->SetRelativeLocationAndRotation(LampPosition, (FVector(405.0, -16.0, 14.0) - LampPosition).Rotation());
    TwinmotionBody->SetLightingChannels(true, true, false);
    TwinmotionSteeringWheel->SetLightingChannels(true, true, false);

    // The chase view and map can open before the driver ever uses the in-cab displays.
    if (FApp::CanEverRender() && FPackageName::DoesPackageExist(TEXT("/Game/Tianmen/Cab/RuntimeDashboard/Fonts/DashboardChinese")))
    {
        RuntimeDashboardFont = LoadObject<UFont>(nullptr,
            TEXT("/Game/Tianmen/Cab/RuntimeDashboard/Fonts/DashboardChinese.DashboardChinese"));
    }
    RuntimeDashboardRoute = MakeShared<TianmenCabDisplays::FRoute>();
    TianmenCabDisplays::LoadRoute(*RuntimeDashboardRoute);
}

void ATianmenGrayboxTruck::CreateDashboardTargets()
{
    if (FApp::CanEverRender())
    {
        const auto MakeScreenTarget = [this](UStaticMeshComponent* Screen, int32 Width, int32 Height,
            bool bNavigation)
        {
            auto* Target = NewObject<UTextureRenderTarget2D>(this);
            Target->ClearColor = FLinearColor(0.004, 0.006, 0.009, 1.0);
            Target->AddressX = TA_Clamp;
            Target->AddressY = TA_Clamp;
            Target->Filter = bNavigation ? TF_Trilinear : TF_Bilinear;
            Target->bAutoGenerateMips = bNavigation;
            Target->MipsSamplerFilter = TF_Bilinear;
            Target->InitCustomFormat(Width, Height, PF_B8G8R8A8, true);
            Target->UpdateResourceImmediate(true);
            auto* Finish = Screen->CreateDynamicMaterialInstance(0);
            if (!Finish) { return static_cast<UTextureRenderTarget2D*>(nullptr); }
            Finish->SetTextureParameterValue(TEXT("ScreenImage"), Target);
            if (bNavigation)
            {
                // Sample a finer level for small map details while keeping the mip chain for motion.
                Finish->SetScalarParameterValue(TEXT("ScreenMipBias"), -0.65f);
                Finish->SetScalarParameterValue(TEXT("ScreenBrightness"), 1.18f);
                Finish->SetScalarParameterValue(TEXT("GlassRoughness"), 0.42f);
                Finish->SetScalarParameterValue(TEXT("GlassSpecular"), 0.12f);
            }
            return Target;
        };
        RuntimeTaskTarget = MakeScreenTarget(RuntimeTaskScreen, 1536, 744, false);
        RuntimeNavigationTarget = MakeScreenTarget(RuntimeNavigationScreen, 1280, 716, true);
    }
    UE_LOG(LogTemp, Display, TEXT("TIANMEN_RUNTIME_DASHBOARD_READY route=%d screens=%d"),
        RuntimeDashboardRoute->Samples.Num(), int32(RuntimeTaskTarget != nullptr) + int32(RuntimeNavigationTarget != nullptr));
}

void ATianmenGrayboxTruck::ShowRuntimeDashboard(bool bVisible)
{
    if (!RuntimeDashboardRoot) { return; }
    // Parked/AI trucks never present the driver's screens.
    if (bVisible && FApp::CanEverRender() && !RuntimeTaskTarget) { CreateDashboardTargets(); }
    UStaticMesh* Body = bVisible ? DashboardTwinBodyMesh.Get() : OriginalTwinBodyMesh.Get();
    if (TwinmotionBody->GetStaticMesh() != Body)
    {
        TwinmotionBody->SetStaticMesh(Body);
        for (const auto& Pair : OriginalTwinBodyMaterials)
        {
            const int32 Index = Body->GetMaterialIndex(Pair.Key);
            TwinmotionBody->SetMaterial(Index, Pair.Value);
        }
    }
    RuntimeDashboardRoot->SetVisibility(bVisible, true);
    TwinCabDial->SetVisibility(bVisible, true);
    TwinCabAngleDial->SetVisibility(bVisible, true);
    TwinCabReadingLight->SetVisibility(bVisible);
}

void ATianmenGrayboxTruck::ToggleNavigationFold()
{
    if (bCabView && RuntimeNavigationHinge)
    {
        bRuntimeNavigationFolded = !bRuntimeNavigationFolded;
        if (!bRuntimeNavigationFolded)
        {
            bRuntimeNavigationHasFrame = false;
        }
    }
}

void ATianmenGrayboxTruck::UpdateRuntimeDashboard(double DeltaSeconds)
{
    if (!RuntimeDashboardRoot) { return; }
    UpdateTwinSpeedometer();
    TwinCabAngleNeedle->SetRelativeRotation(TianmenCabDial::Orientation(
        0.5 + TwinSteeringWheelAngle() / (2.0 * TwinSteeringWheelLockDegrees)));
    const int32 WheelAngle = FMath::RoundToInt(TwinSteeringWheelAngle());
    const FString Readout = WheelAngle == 0 ? TEXT("0\u00b0") : FString::Printf(TEXT("%+d\u00b0"), WheelAngle);
    if (TwinCabAngleReadout->Text.ToString() != Readout)
    {
        TwinCabAngleReadout->SetText(FText::AsCultureInvariant(Readout));
    }
    const double NewPitch = FMath::FInterpConstantTo(RuntimeNavigationPitch,
        bRuntimeNavigationFolded ? FoldedPitch : OpenPitch, DeltaSeconds, 178.0);
    if (RuntimeNavigationPitch != NewPitch)
    {
        RuntimeNavigationPitch = NewPitch;
        RuntimeNavigationHinge->SetRelativeRotation(FRotator(NewPitch, 18.400998, 0.0));
    }
    if (!RuntimeTaskTarget || !RuntimeNavigationTarget || bProbeFreezeScreens) { return; }
    const auto* Mode = GetWorld()->GetAuthGameMode<ATianmenGrayboxGameMode>();
    TianmenCabDisplays::FVehicleView View;
    // Use the driven actor's chassis and nose direction for either role, including in reverse.
    View.LocationCm = GetActorLocation();
    View.HeadingDegrees = GetActorRotation().Yaw;
    View.SpeedKmh = GetSpeedKmh();
    View.SpeedLimitKmh = GetThrottleLimitKmh();
    View.bParked = bParkingBrake;
    View.bReverse = SpeedCmPerSecond < -5.0;
    View.bOffRoad = TravelSupport != ETravelSupport::Road;
    View.ChineseFont = RuntimeDashboardFont;
    View.ScenarioLabel = SceneLabel(Mode ? Mode->GetScenario() : NAME_None, RuntimeDashboardFont != nullptr);
    TianmenCabDisplays::FTaskAssignmentView Assignment;
    if (const auto* TaskFrame = GetDeliveryFrame())
    {
        Assignment = TianmenCabDisplays::ApplyDeliveryFrame(*TaskFrame, View, GetDeliveryFeedback());
    }
    // A parking or service acknowledgement can change either truck while the driver is stopped.
    const FString TaskState = FString::Printf(TEXT("%s/%.1f/%d/%d%d%d/%s/%s/%s/%s/%s/%s/%d/%s/%d/%d/%d"), *View.ScenarioLabel,
        View.SpeedKmh, View.SpeedLimitKmh, View.bParked, View.bReverse, View.bOffRoad,
        *Assignment.NextStep, *Assignment.Destination, *Assignment.Cargo, *Assignment.Teammate,
        *Assignment.TripLabel, *Assignment.Durability, Assignment.SignalStep, *Assignment.LinkTitle,
        int32(Assignment.Notice), int32(Assignment.bLowHealth), int32(Assignment.bMayMerge));
    if (RuntimeTaskState != TaskState && TianmenCabDisplays::DrawTask(this, RuntimeTaskTarget, View, Assignment))
    {
        RuntimeTaskState = TaskState;
    }
    RuntimeNavigationRefreshSeconds -= DeltaSeconds;
    const FString Alert = Assignment.ReplacesInstruments() ? Assignment.LinkTitle + Assignment.NextStep : FString();
    const bool bAlertChanged = Alert != RuntimeNavigationAlert || RuntimeNavigationSignal != Assignment.SignalStep;
    if ((RuntimeNavigationRefreshSeconds <= 0.0 || bAlertChanged) && RuntimeNavigationPitch > FoldedPitch + 1.0)
    {
        RuntimeNavigationRefreshSeconds = MapRefreshSeconds;
        TArray<FVector, TInlineAllocator<4>> OtherTrucks;
        for (TActorIterator<ATianmenGrayboxTruck> It(GetWorld()); It; ++It)
        {
            if (*It != this && It->HasRoadSupport())
            {
                OtherTrucks.Add(It->GetActorLocation());
            }
        }
        const bool bMapMoved = !bRuntimeNavigationHasFrame
            || FVector::DistSquared(RuntimeNavigationLocation, View.LocationCm) >= FMath::Square(MapMovementThresholdCm)
            || FMath::Abs(FMath::FindDeltaAngleDegrees(RuntimeNavigationHeading, View.HeadingDegrees))
                >= MapHeadingThresholdDegrees;
        if ((bAlertChanged || bMapMoved || OtherTrucks != RuntimeOtherTruckLocations)
            && TianmenCabDisplays::DrawNavigation(this, RuntimeNavigationTarget, View, *RuntimeDashboardRoute, OtherTrucks, Assignment))
        {
            RuntimeNavigationAlert = Alert;
            RuntimeNavigationSignal = Assignment.SignalStep;
            RuntimeNavigationLocation = View.LocationCm;
            RuntimeNavigationHeading = View.HeadingDegrees;
            bRuntimeNavigationHasFrame = true;
            RuntimeOtherTruckLocations = OtherTrucks;
        }
    }
}

bool ATianmenGrayboxTruck::VerifyRuntimeDashboard()
{
    if (!FParse::Param(FCommandLine::Get(), TEXT("TianmenRequireDashboard"))) { return true; }
    if (!RuntimeDashboardRoot || !RuntimeNavigationHinge || !RuntimeDashboardRoute
        || RuntimeDashboardRoute->Samples.Num() < 100 || RuntimeDashboardRoute->Stations.IsEmpty())
    {
        UE_LOG(LogTemp, Error, TEXT("Expected the runtime dashboard, road samples and station data"));
        return false;
    }
    if (FParse::Param(FCommandLine::Get(), TEXT("TianmenRequireAdjustedMirrors")) && !bRuntimeMirrorsAdjusted)
    {
        UE_LOG(LogTemp, Error, TEXT("Expected matching translated mirror bodies for the cab and exterior"));
        return false;
    }
    ShowRuntimeDashboard(true);
    const bool bInteriorFits = TwinmotionBody->GetStaticMesh() == DashboardTwinBodyMesh
        && RuntimeDashboardRoot->IsVisible() && RuntimeNavigationHinge->IsVisible();
    ShowRuntimeDashboard(false);
    const bool bExteriorRestored = TwinmotionBody->GetStaticMesh() == OriginalTwinBodyMesh
        && !RuntimeDashboardRoot->IsVisible();
    ShowRuntimeDashboard(bCabView);
    if (!bInteriorFits || !bExteriorRestored)
    {
        UE_LOG(LogTemp, Error, TEXT("Dashboard assembly or native exterior was not restored"));
        return false;
    }
    UE_LOG(LogTemp, Display, TEXT("TIANMEN_RUNTIME_DASHBOARD_OK road=%d stations=%d adjustedMirrors=%d"),
        RuntimeDashboardRoute->Samples.Num(), RuntimeDashboardRoute->Stations.Num(), bRuntimeMirrorsAdjusted ? 1 : 0);
    return true;
}
