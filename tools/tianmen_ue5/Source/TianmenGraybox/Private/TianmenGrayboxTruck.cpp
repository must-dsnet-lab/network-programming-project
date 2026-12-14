#include "TianmenGrayboxTruck.h"

#include "Camera/CameraComponent.h"
#include "Components/BoxComponent.h"
#include "Components/ChildActorComponent.h"
#include "Components/InputComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Engine/StaticMesh.h"
#include "Engine/World.h"
#include "GameFramework/PlayerController.h"
#include "GameFramework/PlayerInput.h"
#include "HAL/PlatformTime.h"
#include "InputCoreTypes.h"
#include "Misc/CommandLine.h"
#include "TianmenDriveModel.h"
#include "TianmenGrayboxGameMode.h"
#include "UObject/ConstructorHelpers.h"

namespace
{
using TianmenDrive::BodyCenterHeightCm;
constexpr double BodyHalfHeightCm = 120.0;
constexpr double SearchAboveCm = 100.0;
constexpr double SearchBelowCm = 170.0;
constexpr double ChaseBackCm = 1120.0;
constexpr double ChaseRiseCm = 405.0;
constexpr double OrbitDegreesPerPixel = 0.006 * 180.0 / UE_PI;
const FName RoadSupport(TEXT("RoadSupport"));
const FName GroundSupport(TEXT("GroundSupport"));

FVector ChassisHalfExtent()
{
    return {TianmenDrive::GrayboxTruck.BodyLengthCm * 0.5, TianmenDrive::GrayboxTruck.BodyWidthCm * 0.5, BodyHalfHeightCm};
}
}

ATianmenGrayboxTruck::ATianmenGrayboxTruck()
{
    PrimaryActorTick.bCanEverTick = true;

    Chassis = CreateDefaultSubobject<UBoxComponent>(TEXT("TruckBodyCollision"));
    SetRootComponent(Chassis);
    Chassis->InitBoxExtent(ChassisHalfExtent());
    Chassis->SetCollisionEnabled(ECollisionEnabled::QueryOnly);
    Chassis->SetCollisionObjectType(ECC_Pawn);
    Chassis->SetCollisionResponseToAllChannels(ECR_Block);
    Chassis->SetGenerateOverlapEvents(false);

    ModelRoot = CreateDefaultSubobject<USceneComponent>(TEXT("TruckModel"));
    ModelRoot->SetupAttachment(Chassis);

    const auto& Truck = TianmenDrive::GrayboxTruck;
    const double Length = Truck.BodyLengthCm;
    const double Width = Truck.BodyWidthCm;
    constexpr double CabLength = 272.0;
    const double BedLength = Length - CabLength;
    AddTruckPart(TEXT("Frame"), FVector(0.0, 0.0, -87.0), FVector(Length * 0.01, Width * 0.01, 0.52));
    CabShell = AddTruckPart(TEXT("Cab"), FVector(BedLength / 2, 0.0, 50.0), FVector(CabLength * 0.01, Width * 0.01, 2.90));
    AddTruckPart(TEXT("BedFloor"), FVector(-CabLength / 2, 0.0, -43.0), FVector(BedLength * 0.01, Width * 0.01, 0.36));
    for (double Side : {-1.0, 1.0})
    {
        AddTruckPart(Side < 0 ? TEXT("BedLeft") : TEXT("BedRight"),
            FVector(-CabLength / 2, Side * (Width / 2 - 11.0), 4.0), FVector(BedLength * 0.01, 0.22, 0.85));
        const double Radius = TianmenDrive::TwinWheelRadiusCm;
        for (int32 Axle = 0; Axle < 4; ++Axle)
        {
            const FName Name(*FString::Printf(TEXT("Wheel%d%s"), Axle + 1, Side < 0 ? TEXT("Left") : TEXT("Right")));
            AddTruckPart(Name, FVector(Truck.RearAxleCm() + TianmenDrive::TwinAxlesAheadOfBogieCm[Axle],
                Side * TianmenDrive::TwinWheelHalfTrackCm, Radius - BodyCenterHeightCm),
                FVector(Radius * 0.02, 0.44, Radius * 0.02));
        }
    }
    AddTruckPart(TEXT("Tailgate"), FVector(-Length / 2 + 17.0, 0.0, 4.0), FVector(0.34, 2.32, 0.85));

    Camera = CreateDefaultSubobject<UCameraComponent>(TEXT("DriveCamera"));
    Camera->SetupAttachment(Chassis);
    Camera->SetAbsolute(true, true, false);
    Camera->SetFieldOfView(82.0f);
    CreateCab();
}

UStaticMeshComponent* ATianmenGrayboxTruck::AddTruckPart(const FName Name, const FVector& Location, const FVector& Scale)
{
    static ConstructorHelpers::FObjectFinder<UStaticMesh> Cube(TEXT("/Engine/BasicShapes/Cube.Cube"));
    UStaticMeshComponent* Part = CreateDefaultSubobject<UStaticMeshComponent>(Name);
    Part->SetupAttachment(ModelRoot);
    Part->SetStaticMesh(Cube.Object);
    Part->SetRelativeLocation(Location);
    Part->SetRelativeScale3D(Scale);
    Part->SetCollisionEnabled(ECollisionEnabled::NoCollision);
    Part->SetGenerateOverlapEvents(false);
    return Part;
}

void ATianmenGrayboxTruck::BeginPlay()
{
    Super::BeginPlay();
    CreateTwinmotionVisual();
    SetCabVisibility(bCabView);
    UpdateCamera(0.0, true);
    if (bCabView)
    {
        UpdateCab(0.0);
    }
}

bool ATianmenGrayboxTruck::FindRoadHeight(const UWorld* World, const AActor* IgnoredActor,
    const FVector& SearchPoint, double& OutHeight, bool bAllowTerrain)
{
    FCollisionQueryParams Query(SCENE_QUERY_STAT(TianmenGroundTrace), true, IgnoredActor);
    FHitResult Hit;
    if (World == nullptr || !World->LineTraceSingleByChannel(Hit,
        SearchPoint + FVector::UpVector * SearchAboveCm, SearchPoint - FVector::UpVector * SearchBelowCm,
        ECC_Visibility, Query))
    {
        return false;
    }
    const AActor* Surface = Hit.GetActor();
    if (Surface == nullptr || (!Surface->ActorHasTag(RoadSupport)
        && !(bAllowTerrain && Surface->ActorHasTag(GroundSupport))) || Hit.ImpactNormal.Z < 0.45)
    {
        return false;
    }
    OutHeight = Hit.ImpactPoint.Z;
    return true;
}

bool ATianmenGrayboxTruck::ResolveRoadPose(const UWorld* World, const AActor* IgnoredActor,
    const FVector2D& Position, double ApproximateRoadZ, double YawDegrees, FVector& OutLocation,
    FRotator& OutRotation, bool bAllowTerrain)
{
    const auto* Truck = Cast<ATianmenGrayboxTruck>(IgnoredActor);
    const TianmenDrive::Geometry& Geometry = Truck != nullptr ? Truck->DriveGeometry() : TianmenDrive::GrayboxTruck;
    const FVector Center(Position.X, Position.Y, ApproximateRoadZ);
    const FVector Direction = FRotator(0.0, YawDegrees, 0.0).Vector();
    double FrontZ;
    double RearZ;
    if (!FindRoadHeight(World, IgnoredActor, Center + Direction * Geometry.FrontAxleCm(), FrontZ, bAllowTerrain)
        || !FindRoadHeight(World, IgnoredActor, Center + Direction * Geometry.RearAxleCm(), RearZ, bAllowTerrain))
    {
        return false;
    }
    const double Slope = (FrontZ - RearZ) / Geometry.WheelbaseCm;
    if (FMath::Abs(Slope) > 0.38)
    {
        return false;
    }
    const double CenterRoadZ = RearZ + Slope * Geometry.RearAxleToCenterCm;
    OutLocation = FVector(Position.X, Position.Y, CenterRoadZ + BodyCenterHeightCm);
    OutRotation = FRotator(FMath::RadiansToDegrees(FMath::Atan(Slope)), YawDegrees, 0.0);
    return true;
}

bool ATianmenGrayboxTruck::PlaceOnRoad(const FVector& RoadPosition, double YawDegrees, bool bParkAfterPlacement)
{
    FVector Location;
    FRotator Rotation;
    if (!ResolveRoadPose(GetWorld(), this, FVector2D(RoadPosition), RoadPosition.Z, YawDegrees, Location, Rotation))
    {
        bHasRoadSupport = false;
        Obstacle = TEXT("Spawn lacks drivable support.");
        return false;
    }
    SetActorLocationAndRotation(Location, Rotation, false, nullptr, ETeleportType::TeleportPhysics);
    SpeedCmPerSecond = Steering = StepBudget = 0.0;
    ControlKeys = {};
    ResetTwinmotionWheels();
    ResetTravel();
    RecenterCabLook();
    bParkingBrake = bParkAfterPlacement;
    bHasRoadSupport = true;
    Obstacle.Reset();
    UpdateCamera(0.0, true);
    return true;
}

void ATianmenGrayboxTruck::AdvanceDriving(double DeltaSeconds, bool bForward, bool bReverse, bool bBrake)
{
    ControlKeys.StepSteering(DeltaSeconds);
    const TianmenDrive::Geometry& Geometry = DriveGeometry();
    const double Curve = TwinmotionVisual != nullptr
        ? TianmenDrive::Curvature(ControlKeys.GetSteering(), SpeedCmPerSecond, Geometry) : 0.0;
    if (AdvanceOffRoad(DeltaSeconds))
    {
        if (TwinmotionVisual != nullptr)
        {
            Steering = ControlKeys.GetSteering();
            UpdateTwinmotionWheels(0.0, Curve);
        }
        return;
    }
    const FVector Location = GetActorLocation();
    const TianmenDrive::State Current{Location.X, Location.Y,
        FMath::DegreesToRadians(GetActorRotation().Yaw), SpeedCmPerSecond, Steering};
    const TianmenDrive::Input Input = ControlKeys.MakeInput(bForward, bReverse, bBrake, bParkingBrake);
    const TianmenDrive::State Next = TianmenDrive::Advance(Current, Input, DeltaSeconds, Geometry);
    Steering = ControlKeys.GetSteering();
    AdvanceTravel(FVector2D(Next.X, Next.Y), FMath::RadiansToDegrees(Next.YawRadians), Next.SpeedCmPerSecond, DeltaSeconds);
    if (TwinmotionVisual != nullptr)
    {
        const FVector2D OldDirection(FMath::Cos(Current.YawRadians), FMath::Sin(Current.YawRadians));
        const FVector2D NewDirection(FRotator(0.0, GetActorRotation().Yaw, 0.0).Vector());
        const FVector2D BogieDisplacement = FVector2D(GetActorLocation() - Location)
            + (OldDirection - NewDirection) * Geometry.RearAxleToCenterCm;
        const double RollingDistance = FVector2D::DotProduct(BogieDisplacement, (OldDirection + NewDirection).GetSafeNormal());
        UpdateTwinmotionWheels(RollingDistance, Curve);
    }
}

void ATianmenGrayboxTruck::Tick(float DeltaSeconds)
{
    Super::Tick(DeltaSeconds);
    const APlayerController* Player = Cast<APlayerController>(Controller);
    if (Player == nullptr || !bHasRoadSupport)
    {
        return;
    }
    ControlKeys.AdvanceClock(FPlatformTime::Seconds());
    if (Delivery)
    {
        TickDelivery(DeltaSeconds, *Player);
    }
    else
    {
        StepBudget += FMath::Min(double(DeltaSeconds), 0.10);
        while (StepBudget >= TianmenDrive::FixedStepSeconds)
        {
            AdvanceDriving(TianmenDrive::FixedStepSeconds, Player->IsInputKeyDown(EKeys::W),
                Player->IsInputKeyDown(EKeys::S), Player->IsInputKeyDown(EKeys::SpaceBar));
            StepBudget -= TianmenDrive::FixedStepSeconds;
        }
    }
    ApplyViewMouseInput(*Player, ViewportSize());
    UpdateCamera(DeltaSeconds, false);
    if (bCabView)
    {
        UpdateCab(DeltaSeconds);
    }
}

void ATianmenGrayboxTruck::ApplyCabMouseDelta(double DeltaX, double DeltaY)
{
    if (bCabView)
    {
        constexpr double DegreesPerMouseUnit = 0.15;
        CabLookYawDegrees = FMath::Clamp(CabLookYawDegrees + DeltaX * DegreesPerMouseUnit, -102.0, 102.0);
        CabLookPitchDegrees = FMath::Clamp(CabLookPitchDegrees + DeltaY * DegreesPerMouseUnit, -28.0, 24.0);
    }
}

void ATianmenGrayboxTruck::RecenterCabLook()
{
    CabLookYawDegrees = CabLookPitchDegrees = 0.0;
}

FVector2D ATianmenGrayboxTruck::ViewportSize() const
{
    int32 Width = 0, Height = 0;
    if (const APlayerController* Player = Cast<APlayerController>(Controller))
    {
        Player->GetViewportSize(Width, Height);
    }
    return Width > 0 && Height > 0 ? FVector2D(Width, Height) : FVector2D(1920, 1080);
}

void ATianmenGrayboxTruck::ApplyViewMouseInput(const APlayerController& Player, const FVector2D& Size)
{
    const bool bLeftDrag = Player.IsInputKeyDown(EKeys::LeftMouseButton);
    const bool bRightDrag = Player.IsInputKeyDown(EKeys::RightMouseButton);
    double DeltaX = 0.0;
    double DeltaY = 0.0;
    if (bOverhead)
    {
        const UPlayerInput* Input = Player.PlayerInput;
        if (Input == nullptr || (!bLeftDrag && !bRightDrag)) { return; }
        // Overview pan already converts mouse travel using the current FOV.
        DeltaX = Input->GetRawKeyValue(EKeys::MouseX);
        DeltaY = Input->GetRawKeyValue(EKeys::MouseY);
    }
    else
    {
        Player.GetInputMouseDelta(DeltaX, DeltaY);
    }
    ApplyViewMouseDelta(DeltaX, DeltaY, bLeftDrag, bRightDrag, Size);
}

void ATianmenGrayboxTruck::ApplyViewMouseDelta(double DeltaX, double DeltaY, bool bLeftDrag, bool bRightDrag,
    const FVector2D& Size)
{
    if (DeltaX == 0.0 && DeltaY == 0.0) { return; }
    if (bOverhead)
    {
        // UE reports upward mouse motion as positive. Overview receives screen pixel deltas.
        if (bRightDrag) { OverviewView.Rotate(DeltaX, -DeltaY); }
        else if (bLeftDrag) { OverviewView.Pan(DeltaX, -DeltaY, Size); }
    }
    else if (bCabView)
    {
        ApplyCabMouseDelta(DeltaX, DeltaY);
    }
    else if (bLeftDrag)
    {
        const double RestElevation = FMath::RadiansToDegrees(FMath::Atan2(ChaseRiseCm, ChaseBackCm));
        OrbitYawDegrees = FRotator::NormalizeAxis(OrbitYawDegrees + DeltaX * OrbitDegreesPerPixel);
        OrbitElevationOffsetDegrees = FMath::Clamp(OrbitElevationOffsetDegrees + DeltaY * OrbitDegreesPerPixel,
            12.0 - RestElevation, 75.0 - RestElevation);
    }
}

void ATianmenGrayboxTruck::UpdateCamera(double DeltaSeconds, bool bSnap)
{
    // The fast 720-degree wheel return smears the spokes. Keep exterior views
    // on the project's normal post process and preserve TSR in every view.
    Camera->PostProcessSettings.bOverride_MotionBlurAmount = bCabView && !bOverhead;
    Camera->PostProcessSettings.MotionBlurAmount = 0.0f;
    if (bOverhead)
    {
        OverviewView.Apply(*Camera, ViewportSize());
        return;
    }
    Camera->bOverrideAspectRatioAxisConstraint = false;
    if (bCabView)
    {
        UpdateCabCamera();
        ApplyImpactToCamera();
        return;
    }
    const FVector Center = GetActorLocation();
    const FRotator Yaw(0.0, GetActorRotation().Yaw, 0.0);
    CameraHeading = bSnap ? Yaw : FMath::RInterpTo(CameraHeading, Yaw, DeltaSeconds, 5.0);
    const FVector RaisedFocus = Center + FVector(0.0, 0.0, 75.0);
    const double RestElevation = FMath::RadiansToDegrees(FMath::Atan2(ChaseRiseCm, ChaseBackCm));
    const FRotator Orbit(-RestElevation - OrbitElevationOffsetDegrees, CameraHeading.Yaw + OrbitYawDegrees, 0.0);
    const double Radius = FMath::Sqrt(FMath::Square(ChaseBackCm) + FMath::Square(ChaseRiseCm));
    FVector ViewLocation = RaisedFocus - Orbit.Vector() * Radius;
    FCollisionQueryParams Query(SCENE_QUERY_STAT(TianmenCamera), false, this);
    FHitResult Hit;
    if (GetWorld()->LineTraceSingleByChannel(Hit, RaisedFocus, ViewLocation, ECC_Visibility, Query))
    {
        ViewLocation = Hit.Location + Hit.Normal * 36.0;
    }
    Camera->SetWorldLocationAndRotation(ViewLocation, (RaisedFocus - ViewLocation).Rotation());
    ApplyImpactToCamera();
}

void ATianmenGrayboxTruck::ApplyImpactToCamera()
{
    if (ImpactStrength <= 0.0)
    {
        return;
    }
    const double Pulse = FMath::Sin(GetWorld()->GetTimeSeconds() * 47.0) * ImpactStrength;
    const double Lateral = FVector::DotProduct(ImpactNormal, GetActorRightVector());
    Camera->AddWorldOffset(ImpactNormal * (12.0 * Pulse));
    Camera->AddWorldRotation(FRotator(1.6 * Pulse, 1.9 * Lateral * Pulse, 2.8 * Lateral * Pulse));
}

void ATianmenGrayboxTruck::SetupPlayerInputComponent(UInputComponent* PlayerInputComponent)
{
    Super::SetupPlayerInputComponent(PlayerInputComponent);
    PlayerInputComponent->BindKey(EKeys::P, IE_Pressed, this, &ThisClass::SetParkingBrake);
    PlayerInputComponent->BindKey(EKeys::F, IE_Pressed, this, &ThisClass::SwitchView);
    PlayerInputComponent->BindKey(EKeys::V, IE_Pressed, this, &ThisClass::ToggleOverview);
    PlayerInputComponent->BindKey(EKeys::C, IE_Pressed, this, &ThisClass::RecenterView);
    PlayerInputComponent->BindKey(EKeys::MouseScrollUp, IE_Pressed, this, &ThisClass::ZoomOverviewIn);
    PlayerInputComponent->BindKey(EKeys::MouseScrollDown, IE_Pressed, this, &ThisClass::ZoomOverviewOut);
    PlayerInputComponent->BindKey(EKeys::N, IE_Pressed, this, &ThisClass::ToggleNavigationFold);
    if (FParse::Param(FCommandLine::Get(), TEXT("TianmenDelivery")))
    {
        PlayerInputComponent->BindKey(EKeys::E, IE_Pressed, this, &ThisClass::ServiceDelivery);
        PlayerInputComponent->BindKey(EKeys::R, IE_Pressed, this, &ThisClass::ReconnectDelivery);
        PlayerInputComponent->BindKey(EKeys::Enter, IE_Pressed, this, &ThisClass::RecoverDelivery);
        PlayerInputComponent->BindKey(EKeys::Escape, IE_Pressed, this, &ThisClass::BeginLeaveDelivery);
        return;
    }
    PlayerInputComponent->BindKey(EKeys::R, IE_Pressed, this, &ThisClass::ResetScenario);
    PlayerInputComponent->BindKey(EKeys::One, IE_Pressed, this, &ThisClass::TestFullRoute);
    PlayerInputComponent->BindKey(EKeys::Two, IE_Pressed, this, &ThisClass::TestMiddleStation);
    PlayerInputComponent->BindKey(EKeys::Three, IE_Pressed, this, &ThisClass::TestShortStation);
    PlayerInputComponent->BindKey(EKeys::Four, IE_Pressed, this, &ThisClass::TestBay);
    PlayerInputComponent->BindKey(EKeys::Five, IE_Pressed, this, &ThisClass::TestSummit);
    PlayerInputComponent->BindKey(EKeys::Six, IE_Pressed, this, &ThisClass::TestHairpin);
    PlayerInputComponent->BindKey(EKeys::Seven, IE_Pressed, this, &ThisClass::TestGuardrail);
    PlayerInputComponent->BindKey(EKeys::Eight, IE_Pressed, this, &ThisClass::TestValleyEdge);
}

void ATianmenGrayboxTruck::SetParkingBrake()
{
    if (Delivery) { QueueDeliveryAction(TEXT("park")); return; }
    bParkingBrake = !bParkingBrake;
}

void ATianmenGrayboxTruck::SwitchView()
{
    bCabView = !bCabView;
    bOverhead = false;
    RecenterCabLook();
    RefreshView();
}

void ATianmenGrayboxTruck::ToggleOverview()
{
    if (bOverhead)
    {
        bOverhead = false;
        bCabView = bCabBeforeOverview;
    }
    else
    {
        bCabBeforeOverview = bCabView;
        bCabView = false;
        bOverhead = true;
        if (!bOverviewInitialized)
        {
            OverviewView.Reset(GetWorld(), GetActorLocation());
            bOverviewInitialized = true;
        }
        SetKeyboardControl(TianmenDrive::KeyboardKey::HoldSteering, false, FPlatformTime::Seconds());
    }
    RefreshView();
}

void ATianmenGrayboxTruck::RefreshView()
{
    SetCabVisibility(bCabView);
    UpdateCamera(0.0, true);
    if (bCabView)
    {
        UpdateCab(0.0);
    }
}

void ATianmenGrayboxTruck::RecenterView()
{
    if (bOverhead) { OverviewView.Reset(GetWorld(), GetActorLocation()); }
    else if (bCabView) { RecenterCabLook(); }
    else { OrbitYawDegrees = OrbitElevationOffsetDegrees = 0.0; }
}

void ATianmenGrayboxTruck::ZoomOverviewIn()
{
    if (bOverhead) { OverviewView.Zoom(1.0); }
}

void ATianmenGrayboxTruck::ZoomOverviewOut()
{
    if (bOverhead) { OverviewView.Zoom(-1.0); }
}

void ATianmenGrayboxTruck::TestFullRoute() { OpenScenario(TEXT("Start")); }
void ATianmenGrayboxTruck::TestMiddleStation() { OpenScenario(TEXT("Middle")); }
void ATianmenGrayboxTruck::TestShortStation() { OpenScenario(TEXT("Short")); }
void ATianmenGrayboxTruck::TestBay() { OpenScenario(TEXT("BayTest")); }
void ATianmenGrayboxTruck::TestSummit() { OpenScenario(TEXT("Summit")); }
void ATianmenGrayboxTruck::TestHairpin() { OpenScenario(TEXT("Hairpin")); }
void ATianmenGrayboxTruck::TestGuardrail() { OpenScenario(TEXT("GuardrailTest")); }
void ATianmenGrayboxTruck::TestValleyEdge() { OpenScenario(TEXT("ValleyEdgeTest")); }
void ATianmenGrayboxTruck::ResetScenario() { OpenScenario(NAME_None); }

void ATianmenGrayboxTruck::OpenScenario(const FName Scenario)
{
    if (ATianmenGrayboxGameMode* Mode = GetWorld()->GetAuthGameMode<ATianmenGrayboxGameMode>())
    {
        Mode->OpenScenario(this, Scenario);
    }
}
