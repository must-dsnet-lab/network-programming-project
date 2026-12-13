#include "TianmenGrayboxTruck.h"

#include "Camera/CameraComponent.h"
#include "Components/SceneCaptureComponent2D.h"
#include "Components/SpotLightComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Components/TextRenderComponent.h"
#include "Engine/World.h"
#include "Engine/StaticMesh.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "Math/RotationMatrix.h"
#include "Misc/App.h"
#include "TianmenCabDial.h"
#include "TianmenGrayboxGameMode.h"
#include "UObject/ConstructorHelpers.h"

namespace
{
constexpr float CabFieldOfView = 101.0f;
constexpr float TwinCabFieldOfView = 96.0f;
constexpr float OriginalTwinCabFieldOfView = 104.0f;
constexpr float ExteriorFieldOfView = 82.0f;
constexpr double SteeringWheelLockDegrees = 720.0;
constexpr double RestPitchDegrees = -6.0;
constexpr double TwinRestPitchDegrees = -10.5;
constexpr double RuntimeTwinRestPitchDegrees = -9.75;
const FVector CabEye(302.0, -66.0, 122.0);
const FVector TwinCabEye(310.0, -61.0, 58.0);
const FVector OriginalTwinCabEye(316.0, -55.0, 55.0);
const FVector RuntimeTwinCabEye(324.0, -49.5, 51.0);
const FVector TwinClusterCenter(392.0, -53.45, 21.0);
const FVector TwinClusterNormal(-0.54049, 0.0, 0.84135);
const FVector TwinClusterUp(0.84135, 0.0, 0.54049);
const FVector WheelCenter(378.0, -65.0, 58.0);
constexpr double WheelRadiusCm = 22.0;
const FLinearColor DashboardColor(0.043f, 0.055f, 0.061f);
const FLinearColor TrimColor(0.14f, 0.16f, 0.18f);
const FLinearColor RimColor(0.021f, 0.024f, 0.026f);
const FLinearColor InstrumentColor(0.016f, 0.047f, 0.062f);
const FLinearColor TerminalColor(0.030f, 0.047f, 0.052f);
const FLinearColor SeatColor(0.068f, 0.087f, 0.100f);
const FLinearColor DisplayBezelColor(0.030f, 0.036f, 0.043f);
const FLinearColor DisplayFaceColor(0.034f, 0.095f, 0.128f);
const FName TwinCabFitted(TEXT("TwinCabFitted"));
const FName TwinCabRecess(TEXT("TwinCabRecess"));
const FName TwinCabDialFace(TEXT("TwinCabDialFace"));
const FName TwinCabEdge(TEXT("TwinCabEdge"));
const FName TwinCabMark(TEXT("TwinCabMark"));
const FName TwinCabNeedle(TEXT("TwinCabNeedle"));
constexpr int32 DialIntervals = 12;

FString CabSiteName(FName Site)
{
    if (Site == TEXT("Start")) { return TEXT("BASE STATION"); }
    if (Site == TEXT("Middle")) { return TEXT("MID STATION"); }
    if (Site == TEXT("Short")) { return TEXT("UPPER SUPPLY"); }
    if (Site == TEXT("BayTest")) { return TEXT("PASSING BAY"); }
    if (Site == TEXT("Summit")) { return TEXT("SUMMIT"); }
    if (Site == TEXT("Hairpin")) { return TEXT("HAIRPIN"); }
    if (Site == TEXT("GuardrailTest")) { return TEXT("GUARDRAIL"); }
    if (Site == TEXT("ValleyEdgeTest")) { return TEXT("VALLEY EDGE"); }
    return TEXT("ROUTE READY");
}

void SetCabText(UTextRenderComponent* Display, const FString& Value)
{
    if (!Display->Text.ToString().Equals(Value))
    {
        Display->SetText(FText::AsCultureInvariant(Value));
    }
}
}

void ATianmenGrayboxTruck::CreateCab()
{
    static ConstructorHelpers::FObjectFinder<UStaticMesh> Cube(TEXT("/Engine/BasicShapes/Cube.Cube"));
    static ConstructorHelpers::FObjectFinder<UStaticMesh> Plane(TEXT("/Engine/BasicShapes/Plane.Plane"));
    static ConstructorHelpers::FObjectFinder<UStaticMesh> Cylinder(TEXT("/Engine/BasicShapes/Cylinder.Cylinder"));
    static ConstructorHelpers::FObjectFinder<UMaterialInterface> CabText(
        TEXT("/Game/Tianmen/Cab/M_GrayboxCabText.M_GrayboxCabText"));

    CabRoot = CreateDefaultSubobject<USceneComponent>(TEXT("GrayboxCab"));
    CabRoot->SetupAttachment(GetRootComponent());

    const auto MakeMesh = [this](const FName Name, USceneComponent* Parent, UStaticMesh* Mesh,
        const FVector& Location, const FVector& Scale, const FRotator& Rotation)
    {
        auto* Part = CreateDefaultSubobject<UStaticMeshComponent>(Name);
        Part->SetupAttachment(Parent);
        Part->SetStaticMesh(Mesh);
        Part->SetRelativeLocationAndRotation(Location, Rotation);
        Part->SetRelativeScale3D(Scale);
        Part->SetCollisionEnabled(ECollisionEnabled::NoCollision);
        Part->SetGenerateOverlapEvents(false);
        Part->SetCastShadow(false);
        Part->SetOnlyOwnerSee(true);
        return Part;
    };
    const auto MakeBox = [&](const FName Name, USceneComponent* Parent, const FVector& Location,
        const FVector& Scale, const FRotator& Rotation = FRotator::ZeroRotator)
    {
        return MakeMesh(Name, Parent, Cube.Object, Location, Scale, Rotation);
    };

    // Component locations are relative to the truck body center, in centimeters.
    MakeBox(TEXT("CabFloor"), CabRoot, FVector(325.0, 0.0, -20.0), FVector(2.78, 2.60, 0.09));
    MakeBox(TEXT("CabRoofHeadliner"), CabRoot, FVector(325.0, 0.0, 189.0), FVector(2.78, 2.60, 0.09));
    MakeBox(TEXT("CabRearWall"), CabRoot, FVector(190.0, 0.0, 85.0), FVector(0.09, 2.60, 2.14));
    MakeBox(TEXT("CabFrontBulkhead"), CabRoot, FVector(458.0, 0.0, 19.0), FVector(0.09, 2.60, 0.80));
    MakeBox(TEXT("CabDashboard"), CabRoot, FVector(426.0, 0.0, 48.0), FVector(0.66, 2.57, 0.28));
    MakeBox(TEXT("CabRoofHeader"), CabRoot, FVector(453.0, 0.0, 185.0), FVector(0.19, 2.57, 0.07));
    MakeMesh(TEXT("CabGlassWindscreen"), CabRoot, Plane.Object, FVector(453.5, 0.0, 122.0),
        FVector(2.46, 1.23, 1.0), FRotationMatrix::MakeFromZX(-FVector::ForwardVector, FVector::RightVector).Rotator());
    CabInstrumentHousing = MakeBox(TEXT("CabInstrumentHousing"), CabRoot, FVector(430.0, -66.0, 85.0),
        FVector(0.115, 0.79, 0.34));
    CabInstrumentScreen = MakeBox(TEXT("CabInstrumentScreen"), CabRoot, FVector::ZeroVector, FVector::OneVector);
    MakeBox(TEXT("CabTerminalMount"), CabRoot, FVector(428.0, 32.0, 74.0), FVector(0.27, 0.45, 0.24));
    CabTerminalHousing = MakeBox(TEXT("CabTerminalHousing"), CabRoot, FVector(418.0, 32.0, 89.0),
        FVector(0.11, 0.43, 0.29));
    CabTerminalScreen = MakeBox(TEXT("CabTerminalScreen"), CabRoot, FVector(411.8, 32.0, 89.0),
        FVector(0.014, 0.37, 0.237));

    for (const int32 Side : {-1, 1})
    {
        const FString Prefix = Side < 0 ? TEXT("CabLeft") : TEXT("CabRight");
        MakeBox(*(Prefix + TEXT("FrontPillar")), CabRoot, FVector(453.0, Side * 125.0, 123.0),
            FVector(0.16, 0.095, 1.30), FRotator(4.0, 0.0, 0.0));
        MakeBox(*(Prefix + TEXT("RearPillar")), CabRoot, FVector(259.0, Side * 125.0, 119.0),
            FVector(0.12, 0.095, 1.34));
        MakeBox(*(Prefix + TEXT("FixedRearWall")), CabRoot, FVector(223.0, Side * 126.0, 87.0),
            FVector(0.65, 0.09, 2.09));
        MakeBox(*(Prefix + TEXT("Door")), CabRoot, FVector(356.0, Side * 126.0, 19.0),
            FVector(1.99, 0.09, 0.77));
        MakeBox(*(Prefix + TEXT("Armrest")), CabRoot, FVector(345.0, Side * 119.0, 45.0),
            FVector(0.91, 0.15, 0.085));
        MakeBox(*(Prefix + TEXT("WindowRail")), CabRoot, FVector(351.0, Side * 126.0, 184.0),
            FVector(2.08, 0.105, 0.065));
        MakeMesh(*(Prefix + TEXT("GlassSide")), CabRoot, Plane.Object, FVector(356.0, Side * 126.0, 120.4),
            FVector(1.89, 1.26, 1.0),
            FRotationMatrix::MakeFromZX(FVector::RightVector * -Side, FVector::ForwardVector).Rotator());
        MakeBox(*(Prefix + TEXT("SeatBase")), CabRoot, FVector(276.0, Side * 66.0, 42.0),
            FVector(0.49, 0.52, 0.15));
        MakeBox(*(Prefix + TEXT("SeatBack")), CabRoot, FVector(251.0, Side * 66.0, 75.0),
            FVector(0.10, 0.50, 0.55), FRotator(8.0, 0.0, 0.0));
        MakeBox(*(Prefix + TEXT("SeatHeadrest")), CabRoot, FVector(246.0, Side * 66.0, 111.0),
            FVector(0.11, 0.31, 0.18));
    }

    CabSteeringWheel = CreateDefaultSubobject<USceneComponent>(TEXT("CabSteeringWheel"));
    CabSteeringWheel->SetupAttachment(CabRoot);
    CabSteeringWheel->SetRelativeLocation(WheelCenter);
    MakeBox(TEXT("CabWheelHub"), CabSteeringWheel, FVector::ZeroVector, FVector(0.09, 0.11, 0.08));
    MakeBox(TEXT("CabWheelSpoke"), CabSteeringWheel, FVector::ZeroVector, FVector(0.03, 0.45, 0.04));
    constexpr int32 RimSegments = 12;
    const auto RimPoint = [](int32 Index)
    {
        const double Angle = Index * UE_TWO_PI / RimSegments;
        return FVector(0.0, WheelRadiusCm * FMath::Cos(Angle), WheelRadiusCm * FMath::Sin(Angle));
    };
    for (int32 Index = 0; Index < RimSegments; ++Index)
    {
        const FVector First = RimPoint(Index);
        const FVector Second = RimPoint(Index + 1);
        const FVector Tangent = Second - First;
        MakeBox(*FString::Printf(TEXT("CabWheelRim%d"), Index), CabSteeringWheel, (First + Second) * 0.5,
            FVector(0.036, (Tangent.Size() + 2.0) / 100.0, 0.038),
            FRotationMatrix::MakeFromYX(Tangent.GetSafeNormal(), FVector::ForwardVector).Rotator());
    }
    MakeBox(TEXT("CabWheelTopMark"), CabSteeringWheel, FVector(-2.2, 0.0, WheelRadiusCm), FVector(0.018, 0.035, 0.028));

    const auto MakeDisplay = [this](const FName Name, const FVector& Position, float Size, const FColor& Color)
    {
        auto* Display = CreateDefaultSubobject<UTextRenderComponent>(Name);
        Display->SetupAttachment(CabRoot);
        Display->SetRelativeLocationAndRotation(Position, FRotator(0.0, 180.0, 0.0));
        Display->SetHorizontalAlignment(EHorizTextAligment::EHTA_Center);
        Display->SetVerticalAlignment(EVerticalTextAligment::EVRTA_TextCenter);
        Display->SetWorldSize(Size);
        Display->SetTextRenderColor(Color);
        if (CabText.Succeeded())
        {
            Display->SetTextMaterial(CabText.Object);
        }
        Display->SetCollisionEnabled(ECollisionEnabled::NoCollision);
        Display->SetCastShadow(false);
        Display->SetOnlyOwnerSee(true);
        return Display;
    };
    CabSpeed = MakeDisplay(TEXT("CabSpeedDisplay"), FVector(423.0, -66.0, 91.0), 12.0f, FColor(230, 250, 255));
    CabStatus = MakeDisplay(TEXT("CabStatusDisplay"), FVector(422.8, -66.0, 78.0), 6.3f, FColor(131, 224, 229));
    CabTerminal = MakeDisplay(TEXT("CabTerminalLabel"), FVector(410.7, 32.0, 88.2),
        4.7f, FColor(143, 175, 184));
    CabTerminal->SetText(FText::AsCultureInvariant(TEXT("TRIP TERMINAL")));
    CabTerminalState = MakeDisplay(TEXT("CabTerminalState"), FVector::ZeroVector, 2.2f, FColor(159, 220, 235));

    const auto MakeGroup = [this](const FName Name, USceneComponent* Parent)
    {
        auto* Group = CreateDefaultSubobject<USceneComponent>(Name);
        Group->SetupAttachment(Parent);
        return Group;
    };
    const auto MakeTrim = [&](const FName Name, USceneComponent* Parent, const FVector& Position, const FVector& Scale,
        const FName Finish, const FRotator& Rotation = FRotator::ZeroRotator)
    {
        auto* Part = MakeBox(Name, Parent, Position, Scale, Rotation);
        Part->ComponentTags.Add(TwinCabFitted);
        Part->ComponentTags.AddUnique(Finish);
        return Part;
    };

    // The stock forward quarter glass dips below the rear pane. Close the
    // dip from inside the door, leaving the native glass and mirror opening intact.
    auto* DoorTrim = MakeGroup(TEXT("TwinInteriorDoorTrim"), CabRoot);
    for (const int32 Side : {-1, 1})
    {
        const FString Prefix = Side < 0 ? TEXT("TwinLeftDoor") : TEXT("TwinRightDoor");
        const double SillY = 2.20 + Side * 102.0;
        MakeTrim(*(Prefix + TEXT("QuarterInfill")), DoorTrim, FVector(371.1, SillY, -10.7),
            FVector(0.343, 0.014, 0.346), TwinCabFitted);
        MakeTrim(*(Prefix + TEXT("WindowSill")), DoorTrim, FVector(341.7, SillY, 5.8),
            FVector(0.914, 0.027, 0.022), TwinCabRecess);
        const FVector FrontLower(387.5, SillY, 6.4);
        const FVector FrontUpper(374.9, 2.20 + Side * 100.4, 69.8);
        const FVector Rail = FrontUpper - FrontLower;
        MakeTrim(*(Prefix + TEXT("ForwardSeal")), DoorTrim, (FrontLower + FrontUpper) * 0.5,
            FVector(0.013, 0.018, Rail.Size() / 100.0), TwinCabRecess,
            FRotationMatrix::MakeFromZX(Rail, FVector::ForwardVector).Rotator());
    }

    TwinCabInstruments = MakeGroup(TEXT("TwinCabInstruments"), CabRoot);
    const FRotator DialCylinder = FRotationMatrix::MakeFromZX(FVector::ForwardVector, FVector::UpVector).Rotator();
    const auto MakeDial = [&](const TCHAR* Name, int32 Minimum, int32 Maximum, const TCHAR* Units,
        TObjectPtr<USceneComponent>& Dial, TObjectPtr<USceneComponent>& Needle)
    {
        const bool bSpeedometer = Minimum == 0;
        Dial = MakeGroup(Name, TwinCabInstruments);
        for (const bool bFace : {false, true})
        {
            const double Diameter = bFace ? 0.123 : 0.142;
            auto* Piece = MakeMesh(*FString::Printf(TEXT("%s_%s"), Name, bFace ? TEXT("Face") : TEXT("Bezel")),
                Dial, Cylinder.Object, FVector(bFace ? 1.22 : 0.62, 0.0, 0.0),
                FVector(Diameter, Diameter, bFace ? 0.0045 : 0.015), DialCylinder);
            Piece->ComponentTags.Append({TwinCabFitted, bFace ? TwinCabDialFace : TwinCabEdge});
        }
        for (int32 Index = 0; Index <= DialIntervals; ++Index)
        {
            const FQuat Angle = TianmenCabDial::Orientation(double(Index) / DialIntervals);
            const bool bMajor = Index % 3 == 0;
            const FVector Position = Angle.RotateVector(FVector(1.49, 0.0, bMajor ? 5.36 : 5.61));
            const FVector MajorTick(0.0021, bSpeedometer ? 0.0040 : 0.0047, bSpeedometer ? 0.011 : 0.0125);
            const FVector MinorTick(0.0021, 0.0024, 0.006);
            MakeTrim(*FString::Printf(TEXT("%s_Tick%d"), Name, Index), Dial, Position,
                bMajor ? MajorTick : MinorTick, TwinCabMark, Angle.Rotator());
            if (bMajor)
            {
                auto* Legend = MakeDisplay(*FString::Printf(TEXT("%s_Legend%d"), Name, Index), FVector::ZeroVector,
                    bSpeedometer ? 1.22f : 1.20f,
                    bSpeedometer ? FColor(200, 213, 221) : FColor(237, 243, 246));
                Legend->SetupAttachment(Dial);
                Legend->SetRelativeLocationAndRotation(Angle.RotateVector(
                    FVector(1.57, 0.0, bSpeedometer ? 4.04 : 3.42)), FRotator::ZeroRotator);
                const int32 Value = Minimum + Index * (Maximum - Minimum) / DialIntervals;
                Legend->SetText(!bSpeedometer && Value > 0
                    ? FText::AsCultureInvariant(FString::Printf(TEXT("+%d"), Value))
                    : FText::AsNumber(Value));
            }
        }
        if (bSpeedometer)
        {
            for (int32 Index = 0; Index < DialIntervals; ++Index)
            {
                const FQuat Angle = TianmenCabDial::Orientation((Index + 0.5) / DialIntervals);
                const FVector Position = Angle.RotateVector(FVector(1.49, 0.0, 5.70));
                MakeTrim(*FString::Printf(TEXT("%s_HalfTick%d"), Name, Index), Dial, Position,
                    FVector(0.0021, 0.0018, 0.0038), TwinCabMark, Angle.Rotator());
            }
        }
        auto* DialUnits = MakeDisplay(*FString::Printf(TEXT("%s_Units"), Name), FVector::ZeroVector,
            0.96f, FColor(180, 199, 211));
        DialUnits->SetupAttachment(Dial);
        DialUnits->SetRelativeLocationAndRotation(FVector(1.57, 0.0, bSpeedometer ? -3.85 : -2.24),
            FRotator::ZeroRotator);
        DialUnits->SetText(FText::AsCultureInvariant(Units));
        Needle = MakeGroup(*FString::Printf(TEXT("%s_Needle"), Name), Dial);
        Needle->SetRelativeLocation(FVector(1.71, 0.0, 0.0));
        Needle->SetRelativeRotation(TianmenCabDial::Orientation(double(-Minimum) / (Maximum - Minimum)));
        MakeTrim(*FString::Printf(TEXT("%s_Stem"), Name), Needle, FVector(0.0, 0.0, 1.76),
            FVector(0.0036, 0.0032, 0.053), TwinCabNeedle);
        auto* Hub = MakeMesh(*FString::Printf(TEXT("%s_Hub"), Name), Dial, Cylinder.Object, FVector(1.89, 0.0, 0.0),
            FVector(0.020, 0.020, 0.007), DialCylinder);
        Hub->ComponentTags.Append({TwinCabFitted, TwinCabEdge});
    };
    MakeDial(TEXT("TwinSpeedometer"), 0, TianmenCabDial::MaximumKmh, TEXT("km/h"), TwinCabDial, TwinCabSpeedNeedle);
    TwinCabSpeedReadout = MakeDisplay(TEXT("TwinSpeedReadout"), FVector::ZeroVector, 1.65f, FColor(219, 243, 248));
    TwinCabSpeedReadout->SetupAttachment(TwinCabDial);
    TwinCabSpeedReadout->SetRelativeLocationAndRotation(FVector(1.91, 0.0, -2.05), FRotator::ZeroRotator);
    TwinCabSpeedReadout->SetText(FText::AsCultureInvariant(TEXT("0.0")));
    MakeDial(TEXT("TwinSteeringDial"), -int32(TwinSteeringWheelLockDegrees), int32(TwinSteeringWheelLockDegrees),
        TEXT("STEER"), TwinCabAngleDial, TwinCabAngleNeedle);
    TwinCabAngleReadout = MakeDisplay(TEXT("TwinSteeringReadout"), FVector::ZeroVector, 1.55f, FColor(234, 247, 250));
    TwinCabAngleReadout->SetupAttachment(TwinCabAngleDial);
    TwinCabAngleReadout->SetRelativeLocationAndRotation(FVector(1.78, 0.0, -3.63), FRotator::ZeroRotator);
    auto* ClusterBack = MakeTrim(TEXT("TwinClusterBack"), TwinCabInstruments, FVector::ZeroVector,
        FVector(0.012, 0.34, 0.113), TwinCabRecess);
    ClusterBack->SetRelativeLocationAndRotation(TwinClusterCenter - TwinClusterNormal * 1.1,
        FRotationMatrix::MakeFromXZ(TwinClusterNormal, TwinClusterUp).Rotator());

    TwinCabControls = MakeGroup(TEXT("TwinCenterConsoleControls"), TwinCabInstruments);
    MakeTrim(TEXT("TwinCenterVentRecess"), TwinCabControls, FVector(0.04, 0.0, 0.0),
        FVector(0.0070, 0.164, 0.050), TwinCabRecess);
    for (int32 Row = 0; Row < 4; ++Row)
    {
        MakeTrim(*FString::Printf(TEXT("TwinCenterVentLouver%d"), Row), TwinCabControls,
            FVector(0.45, 0.0, -1.55 + Row * 1.02), FVector(0.0045, 0.150, 0.0044), TwinCabFitted);
    }
    MakeTrim(TEXT("TwinCenterVentThumbwheel"), TwinCabControls, FVector(0.81, -2.1, 0.0),
        FVector(0.0044, 0.019, 0.010), TwinCabEdge);
    for (int32 Index = -1; Index <= 1; ++Index)
    {
        MakeTrim(*FString::Printf(TEXT("TwinConsoleButton%d"), Index + 1), TwinCabControls,
            FVector(0.47, Index * 3.8, -5.45), FVector(0.0088, 0.027, 0.019), TwinCabFitted);
        MakeTrim(*FString::Printf(TEXT("TwinConsoleButtonLegend%d"), Index + 1), TwinCabControls,
            FVector(0.94, Index * 3.8, -5.45), FVector(0.0024, 0.010, 0.002), TwinCabMark);
    }

    TwinCabReadingLight = CreateDefaultSubobject<USpotLightComponent>(TEXT("TwinCabReadingLight"));
    TwinCabReadingLight->SetupAttachment(CabRoot);
    TwinCabReadingLight->SetMobility(EComponentMobility::Movable);
    TwinCabReadingLight->SetIntensityUnits(ELightUnits::Lumens);
    TwinCabReadingLight->SetIntensity(14.0f);
    TwinCabReadingLight->SetLightColor(FLinearColor(1.0f, 0.93f, 0.83f));
    TwinCabReadingLight->SetAttenuationRadius(130.0f);
    TwinCabReadingLight->SetInnerConeAngle(35.0f);
    TwinCabReadingLight->SetOuterConeAngle(67.0f);
    TwinCabReadingLight->SetSourceRadius(8.0f);
    TwinCabReadingLight->SetCastShadows(false);
    TwinCabReadingLight->SetSpecularScale(0.18f);
    TwinCabReadingLight->SetIndirectLightingIntensity(0.0f);
    TwinCabReadingLight->SetVolumetricScatteringIntensity(0.0f);
    TwinCabReadingLight->SetLightingChannels(false, true, false);

    CreateCabMirrors(Plane.Object, Cube.Object);
    CabRoot->SetVisibility(false, true);
}

void ATianmenGrayboxTruck::SetCabVisibility(bool bVisible)
{
    const bool bTwinCab = TwinmotionBody != nullptr;
    const bool bOriginalTwinCab = bTwinCab && !bTwinCabLayoutPreview;
    CabRoot->SetVisibility(bVisible && !bOriginalTwinCab, true);
    if (CabShell != nullptr)
    {
        CabShell->SetOwnerNoSee(bVisible);
    }
    const float CabFov = bTwinCab ? (bTwinCabLayoutPreview ? TwinCabFieldOfView : OriginalTwinCabFieldOfView) : CabFieldOfView;
    Camera->SetFieldOfView(bVisible ? CabFov : ExteriorFieldOfView);
    if (bOriginalTwinCab)
    {
        ShowRuntimeDashboard(bVisible);
        ShowCabMirrors(bVisible);
        return;
    }

    TArray<USceneComponent*> CabParts;
    CabRoot->GetChildrenComponents(true, CabParts);
    TwinCabInstruments->SetVisibility(bVisible && bTwinCab, true);
    TwinCabReadingLight->SetVisibility(bVisible && bTwinCab);
    if (bTwinCab)
    {
        // The Twinmotion model already includes the cab, seating and steering wheel.
        for (USceneComponent* Child : CabParts)
        {
            auto* Mesh = Cast<UStaticMeshComponent>(Child);
            if (Mesh != nullptr && Mesh != CabInstrumentHousing && Mesh != CabInstrumentScreen
                && Mesh != CabTerminalHousing && Mesh != CabTerminalScreen && !CabMirrorScreens.Contains(Mesh)
                && !Mesh->ComponentHasTag(TwinCabFitted))
            {
                Mesh->SetVisibility(false);
            }
        }
    }
    CabInstrumentScreen->SetVisibility(bVisible && bTwinCab);
    CabTerminalState->SetVisibility(bVisible && bTwinCab);
    const bool bApplyCabMaterials = bVisible && FApp::CanEverRender() && CabMirrorCaptures[0]->TextureTarget == nullptr;
    ShowCabMirrors(bVisible);
    if (!bApplyCabMaterials)
    {
        return;
    }
    UMaterialInterface* ShapeMaterial = LoadObject<UMaterialInterface>(nullptr,
        TEXT("/Engine/BasicShapes/BasicShapeMaterial.BasicShapeMaterial"));
    UMaterialInterface* GlassMaterial = LoadObject<UMaterialInterface>(nullptr,
        TEXT("/Game/Tianmen/Cab/M_GrayboxCabGlass.M_GrayboxCabGlass"));

    if (ShapeMaterial != nullptr)
    {
        UMaterialInterface* ControlMaterial = bTwinCab ? LoadObject<UMaterialInterface>(nullptr,
            TEXT("/Game/Tianmen/Cab/M_TwinCabControls.M_TwinCabControls")) : nullptr;
        UMaterialInterface* CabFinish = ControlMaterial != nullptr ? ControlMaterial : ShapeMaterial;
        const auto MakeFinish = [this, CabFinish](const FLinearColor& Color, float Roughness = 0.48f,
            float Metallic = 0.0f, float Backlight = 0.0f)
        {
            auto* Material = UMaterialInstanceDynamic::Create(CabFinish, this);
            Material->SetVectorParameterValue(TEXT("Color"), Color);
            Material->SetScalarParameterValue(TEXT("Roughness"), Roughness);
            Material->SetScalarParameterValue(TEXT("Metallic"), Metallic);
            Material->SetScalarParameterValue(TEXT("Backlight"), Backlight);
            return Material;
        };
        auto* DashboardFinish = MakeFinish(DashboardColor);
        auto* TrimFinish = MakeFinish(TrimColor);
        auto* WheelFinish = MakeFinish(RimColor);
        auto* WheelMarkFinish = MakeFinish(FLinearColor(0.64f, 0.32f, 0.07f));
        auto* InstrumentFinish = MakeFinish(InstrumentColor);
        auto* TerminalFinish = MakeFinish(TerminalColor);
        auto* SeatFinish = MakeFinish(SeatColor);
        auto* BezelFinish = bTwinCab ? MakeFinish(DisplayBezelColor, 0.45f) : nullptr;
        auto* DisplayFinish = bTwinCab ? MakeFinish(DisplayFaceColor, 0.26f, 0.0f, 0.82f) : nullptr;
        auto* RecessFinish = bTwinCab ? MakeFinish(FLinearColor(0.010f, 0.014f, 0.018f), 0.66f) : nullptr;
        auto* DialFinish = bTwinCab ? MakeFinish(FLinearColor(0.015f, 0.026f, 0.033f), 0.62f, 0.0f, 0.55f) : nullptr;
        auto* EdgeFinish = bTwinCab ? MakeFinish(FLinearColor(0.16f, 0.18f, 0.20f), 0.37f, 0.36f) : nullptr;
        auto* MarkFinish = bTwinCab ? MakeFinish(FLinearColor(0.62f, 0.68f, 0.73f), 0.39f, 0.0f, 0.17f) : nullptr;
        auto* NeedleFinish = bTwinCab ? MakeFinish(FLinearColor(0.86f, 0.105f, 0.033f), 0.31f, 0.0f, 0.23f) : nullptr;
        for (USceneComponent* Child : CabParts)
        {
            auto* Part = Cast<UStaticMeshComponent>(Child);
            if (Part == nullptr || !Part->IsVisible() || CabMirrorScreens.Contains(Part))
            {
                continue;
            }
            if (bTwinCab)
            {
                const bool bScreen = Part == CabInstrumentScreen || Part == CabTerminalScreen;
                UMaterialInterface* Finish = bScreen ? DisplayFinish : BezelFinish;
                if (Part->ComponentHasTag(TwinCabRecess)) { Finish = RecessFinish; }
                else if (Part->ComponentHasTag(TwinCabDialFace)) { Finish = DialFinish; }
                else if (Part->ComponentHasTag(TwinCabEdge)) { Finish = EdgeFinish; }
                else if (Part->ComponentHasTag(TwinCabMark)) { Finish = MarkFinish; }
                else if (Part->ComponentHasTag(TwinCabNeedle)) { Finish = NeedleFinish; }
                Part->SetMaterial(0, Finish);
                continue;
            }
            const FString Name = Part->GetName();
            UMaterialInterface* Finish = DashboardFinish;
            if (Part->GetAttachParent() == CabSteeringWheel)
            {
                Finish = Name == TEXT("CabWheelTopMark") ? WheelMarkFinish : WheelFinish;
            }
            else if (Name.Contains(TEXT("Instrument")))
            {
                Finish = InstrumentFinish;
            }
            else if (Name.Contains(TEXT("TerminalScreen")))
            {
                Finish = TerminalFinish;
            }
            else if (Name.Contains(TEXT("Glass")))
            {
                Finish = GlassMaterial;
                Part->SetVisibility(Finish != nullptr);
            }
            else if (Name.Contains(TEXT("Seat")))
            {
                Finish = SeatFinish;
            }
            else if (Name.Contains(TEXT("Pillar")) || Name.Contains(TEXT("Roof")) || Name.Contains(TEXT("Wall")))
            {
                Finish = TrimFinish;
            }
            if (Finish != nullptr)
            {
                Part->SetMaterial(0, Finish);
            }
        }
    }

}

void ATianmenGrayboxTruck::UpdateCab(double DeltaSeconds)
{
    if (!bCabView)
    {
        return;
    }
    if (TwinmotionBody != nullptr && !bTwinCabLayoutPreview)
    {
        UpdateRuntimeDashboard(DeltaSeconds);
        if (!bProbeFreezeMirrors) { UpdateCabMirrors(DeltaSeconds); }
        return;
    }
    SetCabText(CabSpeed, FString::Printf(TEXT("%.1f km/h"), GetSpeedKmh()));
    if (TwinmotionBody == nullptr)
    {
        SetCabText(CabStatus, FString::Printf(TEXT("%s    LIMIT %02d%s"),
            SpeedCmPerSecond < -5.0 ? TEXT("R") : TEXT("D"), GetThrottleLimitKmh(),
            bParkingBrake ? TEXT("    PARK") : TEXT("")));
        CabSteeringWheel->SetRelativeRotation(FRotator(0.0, 0.0, Steering * SteeringWheelLockDegrees));
    }
    else
    {
        UpdateTwinSpeedometer();
        const double WheelAngle = TwinSteeringWheelAngle();
        TwinCabAngleNeedle->SetRelativeRotation(TianmenCabDial::Orientation(
            0.5 + WheelAngle / (2.0 * TwinSteeringWheelLockDegrees)));
        const int32 DisplayAngle = FMath::RoundToInt(WheelAngle);
        SetCabText(TwinCabAngleReadout, DisplayAngle == 0 ? TEXT("0\u00b0") : FString::Printf(TEXT("%+d\u00b0"), DisplayAngle));
        const bool bReversing = SpeedCmPerSecond < -5.0;
        const TCHAR* Gear = bParkingBrake ? TEXT("P") : (bReversing ? TEXT("R") : TEXT("D"));
        const int32 SpeedLimit = GetThrottleLimitKmh();
        SetCabText(CabStatus, FString::Printf(TEXT("%s   LIMIT %d"), Gear, SpeedLimit));
        const auto* GameMode = GetWorld()->GetAuthGameMode<ATianmenGrayboxGameMode>();
        SetCabText(CabTerminal, CabSiteName(GameMode == nullptr ? NAME_None : GameMode->GetScenario()));
        const TCHAR* State = TEXT("READY");
        if (TravelSupport != ETravelSupport::Road) { State = TEXT("OFF ROAD"); }
        else if (bParkingBrake) { State = TEXT("PARKED"); }
        else if (bReversing) { State = TEXT("REVERSING"); }
        else if (GetSpeedKmh() >= 0.5) { State = TEXT("DRIVING"); }
        else if (SpeedLimit == 0) { State = TEXT("SELECT LIMIT"); }
        SetCabText(CabTerminalState, FString(State));
    }

    UpdateCabMirrors(DeltaSeconds);
}

void ATianmenGrayboxTruck::UpdateTwinSpeedometer()
{
    const double SpeedKmh = GetSpeedKmh();
    TwinCabSpeedNeedle->SetRelativeRotation(TianmenCabDial::Orientation(SpeedKmh / TianmenCabDial::MaximumKmh));
    SetCabText(TwinCabSpeedReadout, FString::Printf(TEXT("%.1f"), SpeedKmh));
}

void ATianmenGrayboxTruck::UpdateCabCamera()
{
    const FTransform Pose = GetActorTransform();
    const bool bTwinCab = TwinmotionBody != nullptr;
    double RestPitch = bTwinCab ? TwinRestPitchDegrees : RestPitchDegrees;
    if (RuntimeDashboardRoot != nullptr)
    {
        RestPitch = RuntimeTwinRestPitchDegrees;
    }
    const FRotator Look(RestPitch + CabLookPitchDegrees, CabLookYawDegrees, 0.0);
    const FRotator Aim = (Pose.GetRotation() * Look.Quaternion()).Rotator();
    FVector EyeInTruck = bTwinCab ? TwinCabEyePosition() : CabEye;
    if (bTwinCab)
    {
        const FVector NeckToEye(4.5, 0.0, 8.0);
        const FRotator HeadTurn(CabLookPitchDegrees, CabLookYawDegrees, 0.0);
        EyeInTruck += HeadTurn.RotateVector(NeckToEye) - NeckToEye;
    }
    Camera->SetWorldLocationAndRotation(Pose.TransformPosition(EyeInTruck), Aim);
}

FVector ATianmenGrayboxTruck::TwinCabEyePosition() const
{
    if (bTwinCabLayoutPreview)
    {
        return TwinCabEye;
    }
    // The seated eye pilot position clears the original header and keeps the task screen in frame.
    return RuntimeDashboardRoot != nullptr ? RuntimeTwinCabEye : OriginalTwinCabEye;
}

void ATianmenGrayboxTruck::FitCabToTwinmotion()
{
    const FRotator ClusterRotation = FRotationMatrix::MakeFromXZ(TwinClusterNormal, TwinClusterUp).Rotator();
    const auto MountDisplay = [](UStaticMeshComponent* Housing, UStaticMeshComponent* Screen,
        const FVector& Position, const FRotator& Rotation, double WidthCm, double HeightCm, double DepthCm)
    {
        Housing->SetRelativeLocationAndRotation(Position, Rotation);
        Housing->SetRelativeScale3D(FVector(DepthCm / 100.0, WidthCm / 100.0, HeightCm / 100.0));
        const FVector Normal = Rotation.Vector();
        const FVector Face = Position + Normal * (DepthCm * 0.5 + 0.04);
        Screen->SetRelativeLocationAndRotation(Face, Rotation);
        Screen->SetRelativeScale3D(FVector(0.002, (WidthCm - 1.5) / 100.0, (HeightCm - 1.3) / 100.0));
        return Face + Normal * 0.19;
    };

    // Keep a central readout visible as the real steering spokes turn across the recessed dial.
    const FVector Readout = MountDisplay(CabInstrumentHousing, CabInstrumentScreen,
        TwinClusterCenter, ClusterRotation, 9.2, 6.6, 1.0);
    CabSpeed->SetRelativeLocationAndRotation(Readout + TwinClusterUp * 1.05, ClusterRotation);
    CabSpeed->SetWorldSize(1.48f);
    CabStatus->SetRelativeLocationAndRotation(Readout - TwinClusterUp * 1.04, ClusterRotation);
    CabStatus->SetWorldSize(0.95f);

    const FRotator FasciaRotation(0.0, 180.0, 0.0);
    TwinCabDial->SetRelativeLocationAndRotation(TwinClusterCenter - FVector(0.0, 10.0, 0.0), ClusterRotation);
    TwinCabAngleDial->SetRelativeLocationAndRotation(TwinClusterCenter + FVector(0.0, 10.0, 0.0), ClusterRotation);
    TwinCabDial->SetRelativeScale3D(FVector(0.68));
    TwinCabAngleDial->SetRelativeScale3D(FVector(0.68));
    TwinCabSpeedNeedle->SetRelativeRotation(TianmenCabDial::Orientation(GetSpeedKmh() / TianmenCabDial::MaximumKmh));
    TwinCabAngleNeedle->SetRelativeRotation(TianmenCabDial::Orientation(0.5));

    // The terminal sits flush on the angled fascia, where the driver can read it at neutral.
    const FVector TerminalNormal(-0.568, -0.823, 0.001);
    const FRotator TerminalRotation = FRotationMatrix::MakeFromXZ(TerminalNormal, FVector::UpVector).Rotator();
    const FVector TerminalPosition = FVector(376.075, 8.0, 8.0) + TerminalNormal * 0.9
        + TerminalRotation.RotateVector(FVector(0.0, 3.5, 2.5));
    const FVector Terminal = MountDisplay(CabTerminalHousing, CabTerminalScreen,
        TerminalPosition, TerminalRotation, 18.0, 10.0, 1.8);
    CabTerminal->SetRelativeLocationAndRotation(Terminal + FVector(0.0, 0.0, 1.54), TerminalRotation);
    CabTerminal->SetWorldSize(2.18f);
    CabTerminalState->SetRelativeLocationAndRotation(Terminal - FVector(0.0, 0.0, 1.45), TerminalRotation);
    CabTerminalState->SetWorldSize(1.74f);

    TwinCabControls->SetRelativeLocationAndRotation(FVector(385.22, -18.0, 2.0), FasciaRotation);
    TwinCabControls->SetRelativeScale3D(FVector(1.0, 0.63, 1.0));

    // Light the opaque cab surfaces only. The road, mirrors and world retain their own lighting.
    const FVector LightPosition(309.0, -15.0, 70.0);
    const FVector LightTarget(371.0, -24.0, 10.0);
    TwinCabReadingLight->SetRelativeLocationAndRotation(LightPosition, (LightTarget - LightPosition).Rotation());
    TwinmotionBody->SetLightingChannels(true, true, false);
    TwinmotionSteeringWheel->SetLightingChannels(true, true, false);
    TArray<USceneComponent*> CabParts;
    CabRoot->GetChildrenComponents(true, CabParts);
    for (USceneComponent* Part : CabParts)
    {
        if (auto* Mesh = Cast<UStaticMeshComponent>(Part); Mesh != nullptr && !CabMirrorScreens.Contains(Mesh))
        {
            Mesh->SetLightingChannels(true, true, false);
        }
    }

}
