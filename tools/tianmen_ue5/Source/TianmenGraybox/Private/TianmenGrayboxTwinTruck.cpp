#include "TianmenGrayboxTruck.h"

#include "Algo/AllOf.h"
#include "Components/BoxComponent.h"
#include "Components/ChildActorComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Misc/CommandLine.h"
#include "Misc/PackageName.h"
#include "Misc/Parse.h"
#include "TianmenDriveModel.h"
#include "UObject/SoftObjectPath.h"

namespace
{
constexpr TCHAR TwinmotionPackage[] = TEXT("/Game/Tianmen/VehicleComparison/TwinTruck/BP_TwinmotionTruck_Local");
constexpr TCHAR TwinmotionClass[] =
    TEXT("/Game/Tianmen/VehicleComparison/TwinTruck/BP_TwinmotionTruck_Local.BP_TwinmotionTruck_Local_C");
const FVector SteeringColumnAxis(0.0, 0.54049, -0.84135);

template <typename ComponentType>
ComponentType* FindPart(AActor& Visual, const TCHAR* PartName)
{
    TInlineComponentArray<USceneComponent*> Parts(&Visual);
    const FString BlueprintTemplate = FString(PartName) + TEXT("_GEN_VARIABLE");
    for (USceneComponent* Part : Parts)
    {
        if (Part->GetFName() == FName(PartName) || Part->GetFName() == FName(*BlueprintTemplate))
        {
            return Cast<ComponentType>(Part);
        }
    }
    return nullptr;
}

bool HasMesh(const UStaticMeshComponent* Component)
{
    return Component != nullptr && Component->GetStaticMesh() != nullptr;
}
}

const TianmenDrive::Geometry& ATianmenGrayboxTruck::DriveGeometry() const
{
    return TianmenDrive::TwinTruck;
}

void ATianmenGrayboxTruck::CreateTwinmotionVisual()
{
#if !__has_include("TianmenTwinMirrorLensData.inl")
    // No locally licensed optical meshes in a source-only build.
    return;
#endif
    if (!FPackageName::DoesPackageExist(TwinmotionPackage))
    {
        return;
    }
    UClass* VisualClass = FSoftClassPath(TwinmotionClass).TryLoadClass<AActor>();
    if (VisualClass == nullptr)
    {
        UE_LOG(LogTemp, Warning, TEXT("Twinmotion truck Blueprint could not be loaded"));
        return;
    }

    auto* Visual = NewObject<UChildActorComponent>(this, TEXT("TwinmotionVisual"));
    Visual->SetupAttachment(ModelRoot);
    Visual->SetMobility(EComponentMobility::Movable);
    Visual->SetChildActorOwnerOnCreation(true);
    Visual->SetRelativeLocation(FVector(TianmenDrive::TwinModelForwardCm, TianmenDrive::TwinModelRightCm,
        -TianmenDrive::BodyCenterHeightCm - TianmenDrive::TwinModelGroundCm));
    Visual->SetChildActorClass(VisualClass);
    Visual->RegisterComponent();

    AActor* MeshActor = Visual->GetChildActor();
    if (MeshActor == nullptr)
    {
        UE_LOG(LogTemp, Warning, TEXT("Twinmotion truck could not create a visual actor"));
        Visual->DestroyComponent();
        return;
    }

    auto* Body = FindPart<UStaticMeshComponent>(*MeshActor, TEXT("Body"));
    auto* SteeringWheel = FindPart<UStaticMeshComponent>(*MeshActor, TEXT("SteeringWheel"));
    auto* Cargo = FindPart<UStaticMeshComponent>(*MeshActor, TEXT("Rubble"));
    auto* Basis = FindPart<USceneComponent>(*MeshActor, TEXT("VisualBasis"));
    TArray<TObjectPtr<UStaticMeshComponent>> Wheels;
    TArray<TObjectPtr<USceneComponent>> Pivots;
    bool bValid = HasMesh(Body) && HasMesh(SteeringWheel) && HasMesh(Cargo) && Basis != nullptr;
    for (int32 Axle = 1; Axle <= 4; ++Axle)
    {
        for (const TCHAR* Side : {TEXT("Left"), TEXT("Right")})
        {
            auto* Wheel = FindPart<UStaticMeshComponent>(*MeshActor, *FString::Printf(TEXT("Wheel%d%s"), Axle, Side));
            Wheels.Add(Wheel);
            USceneComponent* Parent = Basis;
            if (Axle <= 2)
            {
                auto* Pivot = FindPart<USceneComponent>(*MeshActor, *FString::Printf(TEXT("Steer%d%s"), Axle, Side));
                Pivots.Add(Pivot);
                bValid &= Pivot != nullptr && Pivot->GetAttachParent() == Basis;
                Parent = Pivot;
            }
            bValid &= HasMesh(Wheel) && Wheel->GetAttachParent() == Parent;
        }
    }
    if (!bValid)
    {
        UE_LOG(LogTemp, Warning, TEXT("Twinmotion truck is missing a body, tire, or steering pivot"));
        Visual->DestroyComponent();
        return;
    }

    // The child actor supplies meshes and pivots. The pawn is the only collision actor.
    MeshActor->SetActorEnableCollision(false);
    TwinmotionBody = Body;
    TwinmotionSteeringWheel = SteeringWheel;
    TwinmotionCargo = Cargo;
    TwinmotionWheels = MoveTemp(Wheels);
    TwinmotionSteeringPivots = MoveTemp(Pivots);
    TwinmotionVisual = Visual;
    const TianmenDrive::Geometry& Geometry = DriveGeometry();

    for (USceneComponent* Part : ModelRoot->GetAttachChildren())
    {
        if (Part != Visual)
        {
            Part->SetVisibility(false, true);
        }
    }
    const bool bLoaded = !FParse::Param(FCommandLine::Get(), TEXT("TianmenTwinTruckEmpty"));
    TwinmotionCargo->SetVisibility(bLoaded);
    bTwinCabLayoutPreview = FParse::Param(FCommandLine::Get(), TEXT("TianmenCabLayoutPreview"));
    if (bTwinCabLayoutPreview)
    {
        FitCabToTwinmotion();
    }
    else
    {
        CreateRuntimeDashboard();
    }
    FitCabMirrorsToTwinmotion();
    ResetTwinmotionWheels();
    UE_LOG(LogTemp, Display, TEXT("TIANMEN_TWIN_TRUCK_READY load=%s body=%.1fx%.1f cm wheelbase=%.1f cm"),
        bLoaded ? TEXT("loaded") : TEXT("empty"), Geometry.BodyLengthCm, Geometry.BodyWidthCm, Geometry.WheelbaseCm);
}

void ATianmenGrayboxTruck::ResetTwinmotionWheels()
{
    for (double& Roll : TwinmotionWheelRollRadians)
    {
        Roll = 0.0;
    }
    UpdateTwinmotionWheels(0.0, 0.0);
}

void ATianmenGrayboxTruck::UpdateTwinmotionWheels(double BogieDistanceCm, double Curve)
{
    if (TwinmotionVisual == nullptr)
    {
        return;
    }
    for (int32 Index = 0; Index < TwinmotionWheels.Num(); ++Index)
    {
        const int32 Axle = Index / 2;
        const double Track = Index % 2 == 0 ? -TianmenDrive::TwinWheelHalfTrackCm : TianmenDrive::TwinWheelHalfTrackCm;
        const double Ahead = TianmenDrive::TwinAxlesAheadOfBogieCm[Axle];
        if (Index < TwinmotionSteeringPivots.Num())
        {
            const double Angle = TianmenDrive::WheelHeadingRadians(Curve, Ahead, Track);
            TwinmotionSteeringPivots[Index]->SetRelativeRotation(FRotator(0.0, FMath::RadiansToDegrees(Angle), 0.0));
        }
        double& Roll = TwinmotionWheelRollRadians[Index];
        Roll = FMath::Fmod(Roll - BogieDistanceCm * TianmenDrive::WheelDistanceFactor(Curve, Ahead, Track)
            / TianmenDrive::TwinWheelRadiusCm, UE_TWO_PI);
        TwinmotionWheels[Index]->SetRelativeRotation(FQuat(FVector::ForwardVector, Roll));
    }
    // Negate the donor-axis rotation so positive steering turns clockwise from the seat.
    TwinmotionSteeringWheel->SetRelativeRotation(FQuat(SteeringColumnAxis.GetSafeNormal(),
        FMath::DegreesToRadians(-TwinSteeringWheelAngle())));
}

double ATianmenGrayboxTruck::TwinSteeringWheelAngle() const
{
    return Steering * TwinSteeringWheelLockDegrees;
}

bool ATianmenGrayboxTruck::VerifyTwinmotionTruck()
{
    const bool bRequired = FParse::Param(FCommandLine::Get(), TEXT("TianmenRequireTwinTruck"));
    if (TwinmotionVisual == nullptr)
    {
        if (bRequired)
        {
            UE_LOG(LogTemp, Error, TEXT("Expected the Twinmotion driving asset in this build"));
        }
        return !bRequired;
    }
    if (!VerifyRuntimeDashboard())
    {
        return false;
    }
    const auto& Geometry = DriveGeometry();
    const FVector Extent = Chassis->GetUnscaledBoxExtent();
    const bool bExpectedLoaded = !FParse::Param(FCommandLine::Get(), TEXT("TianmenTwinTruckEmpty"));
    if (TwinmotionWheels.Num() != 8 || TwinmotionSteeringPivots.Num() != 4
        || !FMath::IsNearlyEqual(Extent.X * 2.0, Geometry.BodyLengthCm, 0.01)
        || !FMath::IsNearlyEqual(Extent.Y * 2.0, Geometry.BodyWidthCm, 0.01)
        || TwinmotionCargo->IsVisible() != bExpectedLoaded
        || TwinmotionVisual->GetChildActor()->GetActorEnableCollision())
    {
        UE_LOG(LogTemp, Error, TEXT("Twinmotion visual parts or physical bounds do not match the drive profile"));
        return false;
    }

    const double OriginalSteering = Steering;
    const FTransform WheelParent = TwinmotionSteeringWheel->GetAttachParent()->GetComponentTransform();
    const FVector WheelUp = FVector::VectorPlaneProject(WheelParent.InverseTransformVectorNoScale(GetActorUpVector()),
        SteeringColumnAxis.GetSafeNormal()).GetSafeNormal();
    const auto WheelTopShift = [&](double Input)
    {
        Steering = Input;
        UpdateTwinmotionWheels(0.0, TianmenDrive::Curvature(Steering, 250.0, Geometry));
        const FQuat WheelRotation = TwinmotionSteeringWheel->GetRelativeRotation().Quaternion();
        const FVector Shift = WheelParent.TransformVectorNoScale(WheelRotation.RotateVector(WheelUp) - WheelUp);
        return FVector::DotProduct(Shift, GetActorRightVector());
    };
    const double LeftShift = WheelTopShift(-0.125);
    const double RightShift = WheelTopShift(0.125);
    if (LeftShift >= -0.5 || RightShift <= 0.5)
    {
        Steering = OriginalSteering;
        ResetTwinmotionWheels();
        UE_LOG(LogTemp, Error, TEXT("Twinmotion steering wheel reversed from the driver: left %.3f, right %.3f"),
            LeftShift, RightShift);
        return false;
    }

    Steering = 0.55;
    UpdateTwinmotionWheels(75.0, TianmenDrive::Curvature(Steering, 250.0, Geometry));
    const double FrontLeft = TwinmotionSteeringPivots[0]->GetRelativeRotation().Yaw;
    const double FrontRight = TwinmotionSteeringPivots[1]->GetRelativeRotation().Yaw;
    const double SecondRight = TwinmotionSteeringPivots[3]->GetRelativeRotation().Yaw;
    const bool bAllWheelsRolled = Algo::AllOf(TwinmotionWheels, [](const UStaticMeshComponent* Wheel)
    {
        return FMath::Abs(Wheel->GetRelativeRotation().Roll) > 45.0;
    });
    const bool bSteeringWheelMoved = !TwinmotionSteeringWheel->GetRelativeRotation().IsNearlyZero();
    Steering = OriginalSteering;
    ResetTwinmotionWheels();

    if (FrontRight <= FrontLeft || FrontLeft <= SecondRight || SecondRight <= 0.0
        || !bAllWheelsRolled || !bSteeringWheelMoved)
    {
        UE_LOG(LogTemp, Error, TEXT("Twinmotion steering or wheel roll failed: %.2f, %.2f, %.2f"), FrontLeft, FrontRight, SecondRight);
        return false;
    }
    UE_LOG(LogTemp, Display, TEXT("Twinmotion wheel linkage verified: axles 1-2 steer, eight tires roll, wheel and cargo respond"));
    return true;
}
