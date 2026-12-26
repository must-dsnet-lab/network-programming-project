#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Pawn.h"
#include "TianmenGrayboxInput.h"
#include "TianmenOverviewCamera.h"
#include "TianmenGrayboxTruck.generated.h"

class UBoxComponent;
class UCameraComponent;
class UChildActorComponent;
class UProceduralMeshComponent;
class USceneComponent;
class USceneCaptureComponent2D;
class USpotLightComponent;
class UStaticMesh;
class UStaticMeshComponent;
class UTextRenderComponent;
class UTextureRenderTarget2D;
class UMaterialInterface;
class UFont;
struct FTianmenDeliveryDriver;
struct FTianmenDeliveryMenu;
struct FTianmenDeliveryOptions;
struct FTianmenDeliveryFrame;
struct FTianmenDeliveryFeedback;
struct FTianmenDeliveryPose;

namespace TianmenDrive { struct Geometry; }
namespace TianmenCabDisplays { struct FRoute; }

enum class ETravelSupport : uint8 { Road, Slope, Airborne, Stopped };

UCLASS()
class TIANMENGRAYBOX_API ATianmenGrayboxTruck : public APawn
{
    GENERATED_BODY()

public:
    ATianmenGrayboxTruck();

    bool PlaceOnRoad(const FVector& RoadPosition, double YawDegrees, bool bParkAfterPlacement = false);
    bool MoveToRoadPose(const FVector2D& Position, double YawDegrees, FString& OutObstacle);
    static bool FindRoadHeight(const UWorld* World, const AActor* IgnoredActor,
        const FVector& SearchPoint, double& OutHeight, bool bAllowTerrain = false);
    static bool ResolveRoadPose(const UWorld* World, const AActor* IgnoredActor,
        const FVector2D& Position, double ApproximateRoadZ, double YawDegrees, FVector& OutLocation,
        FRotator& OutRotation, bool bAllowTerrain = false);

    double GetSpeedKmh() const { return FMath::Abs(SpeedCmPerSecond) * 0.036; }
    int32 GetThrottleLimitKmh() const { return static_cast<int32>(ControlKeys.GetSpeedLimitKmh()); }
    bool IsInCabView() const { return bCabView; }
    bool IsInOverview() const { return bOverhead; }
    bool IsParked() const { return bParkingBrake; }
    const FTianmenDeliveryFrame* GetDeliveryFrame() const;
    const FTianmenDeliveryFeedback* GetDeliveryFeedback() const;
    FString GetObstacle() const { return Obstacle; }
    bool HasRoadSupport() const { return bHasRoadSupport; }
    double GetImpactStrength() const { return ImpactStrength; }
    FVector GetImpactNormal() const { return ImpactNormal; }
    bool IsSlopeOrFalling() const { return TravelSupport == ETravelSupport::Slope || TravelSupport == ETravelSupport::Airborne; }
    bool IsAirborne() const { return TravelSupport == ETravelSupport::Airborne; }
    bool IsPartlySupported() const { return RoadAxleSupport == 1 || RoadAxleSupport == 2; }
    bool IsOnTerrainSupport() const { return TravelSupport == ETravelSupport::Slope; }

protected:
    virtual void Tick(float DeltaSeconds) override;
    virtual void BeginPlay() override;
    virtual void SetupPlayerInputComponent(UInputComponent* PlayerInputComponent) override;

private:
    friend class ATianmenGrayboxGameMode;
    friend class ATianmenGrayboxHUD;
    friend class ATianmenGrayboxPlayerController;

    static constexpr double TwinSteeringWheelLockDegrees = 720.0;

    void SetParkingBrake();
    TSharedPtr<FTianmenDeliveryDriver> Delivery;
    bool StartDelivery(ATianmenGrayboxTruck* Other, const FTianmenDeliveryOptions& Options);
    void TickDelivery(float DeltaSeconds, const APlayerController& Player);
    double ApplyDeliveryPose(const FTianmenDeliveryPose& Pose, ETeleportType MoveType);
    void QueueDeliveryAction(const TCHAR* Action);
    void ServiceDelivery();
    void ReconnectDelivery();
    void RecoverDelivery();
    const FTianmenDeliveryMenu* DeliveryMenu() const;
    bool HandleDeliveryMenuKey(const FKey& Key, EInputEvent Event);
    void SetDeliveryMenuOpen(bool bOpen);
    void BeginLeaveDelivery();
    void LeaveDelivery();
    void SwitchView();
    void ToggleOverview();
    void RefreshView();
    void RecenterView();
    void ZoomOverviewIn();
    void ZoomOverviewOut();
    void RecenterCabLook();
    void ToggleNavigationFold();
    void ApplyCabMouseDelta(double DeltaX, double DeltaY);
    void ApplyViewMouseInput(const APlayerController& Player, const FVector2D& Size);
    void ApplyViewMouseDelta(double DeltaX, double DeltaY, bool bLeftDrag, bool bRightDrag,
        const FVector2D& ViewportSize);
    FVector2D ViewportSize() const;
    void TestFullRoute();
    void TestMiddleStation();
    void TestShortStation();
    void TestBay();
    void TestSummit();
    void TestHairpin();
    void TestGuardrail();
    void TestValleyEdge();
    void ResetScenario();
    void OpenScenario(const FName Scenario);

    UStaticMeshComponent* AddTruckPart(const FName Name, const FVector& Location, const FVector& Scale);
    const TianmenDrive::Geometry& DriveGeometry() const;
    void CreateTwinmotionVisual();
    void ResetTwinmotionWheels();
    void UpdateTwinmotionWheels(double BogieDistanceCm, double Curvature);
    double TwinSteeringWheelAngle() const;
    bool VerifyTwinmotionTruck();
    void CreateCab();
    void CreateCabMirrors(UStaticMesh* Plane, UStaticMesh* Cube);
    void FitCabMirrorsToTwinmotion();
    void ShowCabMirrors(bool bVisible);
    void UpdateCabMirrors(double DeltaSeconds);
    void UpdateTwinMirrorOptics(int32 Index);
    void FitCabToTwinmotion();
    void CreateRuntimeDashboard();
    void CreateDashboardTargets();
    void ShowRuntimeDashboard(bool bVisible);
    void UpdateRuntimeDashboard(double DeltaSeconds);
    bool VerifyRuntimeDashboard();
    void UpdateCab(double DeltaSeconds);
    void SetCabVisibility(bool bVisible);
    void UpdateCabCamera();
    void UpdateTwinSpeedometer();
    FVector TwinCabEyePosition() const;
    void UpdateCamera(double DeltaSeconds, bool bSnap);
    void ApplyImpactToCamera();
    void SetKeyboardControl(TianmenDrive::KeyboardKey Key, bool bDown, double EventSeconds);
    void CancelKeyboardControls();
    void AdvanceDriving(double DeltaSeconds, bool bForward, bool bReverse, bool bBrake);
    void AdvanceTravel(const FVector2D& Position, double YawDegrees, double ProposedSpeedCmPerSecond, double DeltaSeconds);
    bool AdvanceOffRoad(double DeltaSeconds);
    void ResetTravel();
    void RegisterImpact(const FHitResult& Hit, const FVector& Velocity);

    UPROPERTY(VisibleAnywhere)
    TObjectPtr<UBoxComponent> Chassis;

    UPROPERTY(VisibleAnywhere)
    TObjectPtr<UCameraComponent> Camera;

    UPROPERTY(VisibleAnywhere)
    TObjectPtr<USceneComponent> ModelRoot;

    UPROPERTY()
    TObjectPtr<UChildActorComponent> TwinmotionVisual;

    UPROPERTY()
    TObjectPtr<UStaticMeshComponent> TwinmotionBody;

    UPROPERTY()
    TObjectPtr<UStaticMeshComponent> TwinmotionSteeringWheel;

    UPROPERTY()
    TObjectPtr<UStaticMeshComponent> TwinmotionCargo;

    UPROPERTY()
    TArray<TObjectPtr<UStaticMeshComponent>> TwinmotionWheels;

    UPROPERTY()
    TArray<TObjectPtr<USceneComponent>> TwinmotionSteeringPivots;

    UPROPERTY()
    TObjectPtr<USceneComponent> CabRoot;

    UPROPERTY()
    TObjectPtr<USceneComponent> CabSteeringWheel;

    UPROPERTY()
    TObjectPtr<USceneComponent> TwinCabInstruments;

    UPROPERTY()
    TObjectPtr<USceneComponent> TwinCabDial;

    UPROPERTY()
    TObjectPtr<USceneComponent> TwinCabSpeedNeedle;

    UPROPERTY()
    TObjectPtr<UTextRenderComponent> TwinCabSpeedReadout;

    UPROPERTY()
    TObjectPtr<USceneComponent> TwinCabAngleDial;

    UPROPERTY()
    TObjectPtr<USceneComponent> TwinCabAngleNeedle;

    UPROPERTY()
    TObjectPtr<UTextRenderComponent> TwinCabAngleReadout;

    UPROPERTY()
    TObjectPtr<USceneComponent> TwinCabControls;

    UPROPERTY()
    TObjectPtr<USpotLightComponent> TwinCabReadingLight;

    UPROPERTY()
    TObjectPtr<UStaticMeshComponent> CabShell;

    UPROPERTY()
    TObjectPtr<UTextRenderComponent> CabSpeed;

    UPROPERTY()
    TObjectPtr<UTextRenderComponent> CabStatus;

    UPROPERTY()
    TObjectPtr<UTextRenderComponent> CabTerminal;

    UPROPERTY()
    TObjectPtr<UTextRenderComponent> CabTerminalState;

    UPROPERTY()
    TObjectPtr<UStaticMeshComponent> CabInstrumentHousing;

    UPROPERTY()
    TObjectPtr<UStaticMeshComponent> CabInstrumentScreen;

    UPROPERTY()
    TObjectPtr<UStaticMeshComponent> CabTerminalHousing;

    UPROPERTY()
    TObjectPtr<UStaticMeshComponent> CabTerminalScreen;

    UPROPERTY()
    TArray<TObjectPtr<USceneCaptureComponent2D>> CabMirrorCaptures;

    UPROPERTY()
    TArray<TObjectPtr<UStaticMeshComponent>> CabMirrorScreens;

    UPROPERTY()
    TArray<TObjectPtr<UProceduralMeshComponent>> TwinMirrorLenses;

    UPROPERTY()
    TObjectPtr<UStaticMesh> OriginalTwinBodyMesh;

    UPROPERTY()
    TObjectPtr<UStaticMesh> DashboardTwinBodyMesh;

    UPROPERTY()
    TMap<FName, TObjectPtr<UMaterialInterface>> OriginalTwinBodyMaterials;

    UPROPERTY()
    TObjectPtr<USceneComponent> RuntimeDashboardRoot;

    UPROPERTY()
    TObjectPtr<USceneComponent> RuntimeNavigationHinge;

    UPROPERTY()
    TObjectPtr<UStaticMeshComponent> RuntimeTaskScreen;

    UPROPERTY()
    TObjectPtr<UStaticMeshComponent> RuntimeNavigationScreen;

    UPROPERTY()
    TObjectPtr<UTextureRenderTarget2D> RuntimeTaskTarget;

    UPROPERTY()
    TObjectPtr<UTextureRenderTarget2D> RuntimeNavigationTarget;

    UPROPERTY()
    TObjectPtr<UFont> RuntimeDashboardFont;

    TSharedPtr<TianmenCabDisplays::FRoute> RuntimeDashboardRoute;
    FString RuntimeTaskState;
    FString RuntimeNavigationAlert;
    int32 RuntimeNavigationSignal = 0;
    FVector RuntimeNavigationLocation = FVector::ZeroVector;
    double RuntimeNavigationHeading = 0.0;
    double RuntimeNavigationRefreshSeconds = 0.0;
    double RuntimeNavigationPitch = -16.0;
    bool bRuntimeNavigationHasFrame = false;
    TArray<FVector, TInlineAllocator<4>> RuntimeOtherTruckLocations;
    bool bRuntimeNavigationFolded = false;
    bool bRuntimeMirrorsAdjusted = false;

    TianmenDrive::KeyboardControls ControlKeys;
    double TwinmotionWheelRollRadians[8]{};
    double SpeedCmPerSecond = 0.0;
    double Steering = 0.0;
    double StepBudget = 0.0;
    double CabMirrorUpdateSeconds = 0.0;
    // Used only by the offscreen render probe for paired measurements.
    bool bProbeFreezeMirrors = false;
    bool bProbeFreezeScreens = false;
    FVector MirrorEyeCm[4]{};
    int32 CabNextMirror = 0;
    bool bParkingBrake = false;
    bool bHasRoadSupport = false;
    bool bCabView = false;
    bool bTwinCabLayoutPreview = false;
    bool bOverhead = false;
    bool bOverviewInitialized = false;
    bool bCabBeforeOverview = false;
    double CabLookYawDegrees = 0.0;
    double CabLookPitchDegrees = 0.0;
    double OrbitYawDegrees = 0.0;
    double OrbitElevationOffsetDegrees = 0.0;
    FRotator CameraHeading;
    TianmenOverview::FView OverviewView;
    FString Obstacle;

    ETravelSupport TravelSupport = ETravelSupport::Road;
    uint8 RoadAxleSupport = 3;
    FVector OffRoadVelocity = FVector::ZeroVector;
    FVector ImpactNormal = FVector::ZeroVector;
    FVector ContactVelocity = FVector::ZeroVector;
    double ImpactStrength = 0.0;
    double ImpactCooldown = 0.0;
    double DepartureHeightCm = 0.0;
};
