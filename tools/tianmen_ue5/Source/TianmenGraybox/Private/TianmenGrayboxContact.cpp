#include "TianmenGrayboxTruck.h"

#include "Components/BoxComponent.h"
#include "Engine/World.h"
#include "Math/RotationMatrix.h"
#include "TianmenContactModel.h"
#include "TianmenDriveModel.h"

namespace
{
using TianmenDrive::BodyCenterHeightCm;
constexpr double MaxRoadStepCm = 45.0;
constexpr double MaxFallFromRoadCm = 3'500.0;
const FName RoadSupport(TEXT("RoadSupport"));
const FName GroundSupport(TEXT("GroundSupport"));
const FName Guardrails(TEXT("Guardrails"));
const FName RoadsideWalls(TEXT("RoadsideWalls"));

bool SweepChassis(const ATianmenGrayboxTruck& Truck, const UBoxComponent& Body, const FVector& Start,
    const FVector& End, const FRotator& Rotation, FHitResult& Hit)
{
    if (Start.Equals(End, 0.0001))
    {
        return false;
    }
    FCollisionQueryParams Query(SCENE_QUERY_STAT(TianmenTruckSweep), false, &Truck);
    return Truck.GetWorld()->SweepSingleByChannel(Hit, Start, End, Rotation.Quaternion(), ECC_Pawn,
        FCollisionShape::MakeBox(Body.GetScaledBoxExtent()), Query);
}

bool IsSupportingHit(const FHitResult& Hit)
{
    const AActor* Surface = Hit.GetActor();
    const bool bCanSupport = Surface != nullptr
        && (Surface->ActorHasTag(GroundSupport) || Surface->ActorHasTag(RoadSupport));
    return TianmenContact::IsSupportingContact(bCanSupport, Hit.ImpactNormal.Z);
}

bool FindHullSupport(const ATianmenGrayboxTruck& Truck, const UBoxComponent& Body, const FVector& Position,
    const FRotator& Rotation, FHitResult& Hit)
{
    return SweepChassis(Truck, Body, Position + FVector::UpVector * 10.0,
        Position - FVector::UpVector * 42.0, Rotation, Hit) && IsSupportingHit(Hit);
}

FVector SlideAtContact(const ATianmenGrayboxTruck& Truck, const UBoxComponent& Body, const FVector& Start,
    const FVector& End, const FRotator& Rotation, const FHitResult& Hit)
{
    const FVector Normal = Hit.ImpactNormal;
    const FVector FirstContact = FMath::Lerp(Start, End, double(Hit.Time));
    const double Skin = Hit.bStartPenetrating ? FMath::Clamp(double(Hit.PenetrationDepth) + 0.8, 0.8, 15.0) : 0.8;
    const FVector SlideStart = FirstContact + Normal * Skin;
    const FVector SlideEnd = SlideStart + FVector::VectorPlaneProject(End - FirstContact, Normal);
    FHitResult SlideHit;
    const bool bBlocked = SweepChassis(Truck, Body, SlideStart, SlideEnd, Rotation, SlideHit);
    return FMath::Lerp(SlideStart, SlideEnd,
        bBlocked ? FMath::Max(0.0, double(SlideHit.Time) - 0.02) : 1.0);
}

const TCHAR* ContactName(const AActor* Actor)
{
    if (Actor == nullptr)
    {
        return TEXT("Obstacle");
    }
    if (Actor->IsA<ATianmenGrayboxTruck>())
    {
        return TEXT("Truck");
    }
    if (Actor->ActorHasTag(Guardrails))
    {
        return TEXT("Guardrail");
    }
    if (Actor->ActorHasTag(RoadsideWalls))
    {
        return TEXT("Roadside wall");
    }
    return Actor->ActorHasTag(GroundSupport) ? TEXT("Terrain") : TEXT("Road surface");
}
}

void ATianmenGrayboxTruck::ResetTravel()
{
    TravelSupport = ETravelSupport::Road;
    RoadAxleSupport = 3;
    OffRoadVelocity = ImpactNormal = ContactVelocity = FVector::ZeroVector;
    ImpactStrength = ImpactCooldown = DepartureHeightCm = 0.0;
}

bool ATianmenGrayboxTruck::MoveToRoadPose(const FVector2D& Position, double YawDegrees, FString& OutObstacle)
{
    OutObstacle.Reset();
    const FVector Current = GetActorLocation();
    FVector Location;
    FRotator Rotation;
    if (!ResolveRoadPose(GetWorld(), this, Position, Current.Z - BodyCenterHeightCm, YawDegrees, Location, Rotation, true)
        || FMath::Abs(Location.Z - Current.Z) > MaxRoadStepCm)
    {
        OutObstacle = TEXT("No drivable support below the axles.");
        return false;
    }
    FHitResult Hit;
    if (SweepChassis(*this, *Chassis, Current, Location, Rotation, Hit))
    {
        OutObstacle = ContactName(Hit.GetActor());
        return false;
    }
    SetActorLocationAndRotation(Location, Rotation, false);
    return true;
}

void ATianmenGrayboxTruck::RegisterImpact(const FHitResult& Hit, const FVector& Velocity)
{
    const FVector Normal = Hit.ImpactNormal.GetSafeNormal();
    const double NormalSpeed = FMath::Max(0.0, -FVector::DotProduct(Velocity, Normal));
    const double Strength = TianmenContact::ImpactStrengthFromSpeed(NormalSpeed);
    if (Strength > 0.0 && (ImpactCooldown <= 0.0 || Strength > ImpactStrength + 0.25))
    {
        ImpactStrength = Strength;
        ImpactNormal = Normal;
        ImpactCooldown = 0.28;
    }
    Obstacle = FString::Printf(TEXT("%s contact"), ContactName(Hit.GetActor()));
}

void ATianmenGrayboxTruck::AdvanceTravel(const FVector2D& Position, double YawDegrees,
    double ProposedSpeedCmPerSecond, double DeltaSeconds)
{
    const FVector Current = GetActorLocation();
    const FVector2D AdjustedPosition = Position + FVector2D(ContactVelocity) * DeltaSeconds;
    const FRotator Facing = GetActorRotation();
    const TianmenDrive::Geometry& Geometry = DriveGeometry();
    const double FrontAxleCm = Geometry.FrontAxleCm();
    const double RearAxleCm = Geometry.RearAxleCm();
    const FVector Direction = FRotator(0.0, YawDegrees, 0.0).Vector();
    const FVector CenterProbe(AdjustedPosition.X, AdjustedPosition.Y, Current.Z - BodyCenterHeightCm);
    const double PitchSine = FMath::Sin(FMath::DegreesToRadians(Facing.Pitch));
    auto FindAxle = [&](double Axle, double& Height)
    {
        const FVector Probe = CenterProbe + Direction * Axle + FVector::UpVector * (PitchSine * Axle);
        return FindRoadHeight(GetWorld(), this, Probe, Height, true) && FMath::Abs(Height - Probe.Z) <= MaxRoadStepCm;
    };
    double FrontHeight = 0.0;
    double RearHeight = 0.0;
    bool bFrontSupported = FindAxle(FrontAxleCm, FrontHeight);
    bool bRearSupported = FindAxle(RearAxleCm, RearHeight);
    FVector Target(AdjustedPosition.X, AdjustedPosition.Y, Current.Z);
    FRotator Rotation(Facing.Pitch, YawDegrees, Facing.Roll);
    if (bFrontSupported && bRearSupported)
    {
        const double Grade = (FrontHeight - RearHeight) / Geometry.WheelbaseCm;
        if (FMath::Abs(Grade) <= 0.38)
        {
            Target.Z = RearHeight - Grade * RearAxleCm + BodyCenterHeightCm;
            Rotation.Pitch = FMath::RadiansToDegrees(FMath::Atan(Grade));
            Rotation.Roll = 0.0;
        }
        else
        {
            // At a steep discontinuity, keep the higher local contact and let the other end tip.
            bFrontSupported = FrontHeight > RearHeight;
            bRearSupported = !bFrontSupported;
        }
    }
    const bool bOneAxle = bFrontSupported != bRearSupported;
    const double Ground = bFrontSupported ? FrontHeight : RearHeight;
    const double PivotAxle = bFrontSupported ? FrontAxleCm : RearAxleCm;
    auto SetPivotHeight = [&](double Pitch)
    {
        Rotation.Pitch = Pitch;
        Target.Z = Ground + BodyCenterHeightCm - PivotAxle * FMath::Sin(FMath::DegreesToRadians(Pitch));
    };
    if (bOneAxle)
    {
        SetPivotHeight(TianmenContact::PitchOnSingleAxle(Facing.Pitch, bFrontSupported, bRearSupported, DeltaSeconds));
    }

    auto IsDeckSupport = [](const FHitResult& Contact)
    {
        const AActor* Surface = Contact.GetActor();
        return Surface != nullptr && Surface->ActorHasTag(RoadSupport) && IsSupportingHit(Contact);
    };
    FHitResult Hit;
    bool bBlocked = SweepChassis(*this, *Chassis, Current, Target, Rotation, Hit);
    if (bBlocked && bOneAxle && IsDeckSupport(Hit))
    {
        // The belly can touch the lip while one axle is hanging. Hold the last feasible pitch
        // to move along the support and try tipping a little farther on the following step.
        SetPivotHeight(Facing.Pitch);
        bBlocked = SweepChassis(*this, *Chassis, Current, Target, Rotation, Hit);
        if (bBlocked && IsDeckSupport(Hit))
        {
            Target = SlideAtContact(*this, *Chassis, Current, Target, Rotation, Hit);
            bBlocked = false;
        }
    }
    if (bBlocked)
    {
        const FVector Velocity = (Target - Current).GetSafeNormal2D() * FMath::Abs(ProposedSpeedCmPerSecond) + ContactVelocity;
        RegisterImpact(Hit, Velocity);
        const FVector Normal = Hit.ImpactNormal.GetSafeNormal2D();
        const double ApproachSpeed = FMath::Max(0.0, -FVector::DotProduct(Velocity, Normal));
        const double Ratio = ApproachSpeed / FMath::Max(Velocity.Size2D(), 1.0);
        SpeedCmPerSecond = ProposedSpeedCmPerSecond * TianmenContact::TangentialSpeedFraction(Ratio);
        ContactVelocity = Normal * TianmenContact::ReboundSpeed(ApproachSpeed);
        // Stop just short of the surface, including for contacts at the end of a small step.
        if (!Hit.bStartPenetrating)
        {
            SetActorLocation(FMath::Lerp(Current, Target, FMath::Max(0.0, double(Hit.Time) - 0.02)), false);
        }
        return;
    }

    SetActorLocationAndRotation(Target, Rotation, false);
    RoadAxleSupport = (bFrontSupported ? 1 : 0) | (bRearSupported ? 2 : 0);
    SpeedCmPerSecond = ProposedSpeedCmPerSecond;
    if (RoadAxleSupport == 0)
    {
        OffRoadVelocity = (Target - Current).GetSafeNormal2D() * FMath::Abs(ProposedSpeedCmPerSecond);
        DepartureHeightCm = Current.Z;
        TravelSupport = ETravelSupport::Airborne;
        Obstacle = TEXT("Wheels lost ground support");
    }
    else if (ImpactCooldown <= 0.0)
    {
        Obstacle.Reset();
    }
}

bool ATianmenGrayboxTruck::AdvanceOffRoad(double DeltaSeconds)
{
    ImpactCooldown = FMath::Max(0.0, ImpactCooldown - DeltaSeconds);
    ImpactStrength *= FMath::Exp(-12.0 * DeltaSeconds);
    if (ImpactStrength < 0.01)
    {
        ImpactStrength = 0.0;
    }
    ContactVelocity *= FMath::Max(0.0, 1.0 - 9.0 * DeltaSeconds);
    if (TravelSupport == ETravelSupport::Road || TravelSupport == ETravelSupport::Stopped)
    {
        return TravelSupport == ETravelSupport::Stopped;
    }

    const FVector Current = GetActorLocation();
    const FRotator Facing = GetActorRotation();
    const FVector Gravity(0.0, 0.0, -TianmenContact::GravityCmPerSecondSquared);
    FHitResult Support;
    const bool bWasSupported = TravelSupport == ETravelSupport::Slope
        && FindHullSupport(*this, *Chassis, Current, Facing, Support);
    FVector Location = Current;
    if (bWasSupported)
    {
        const FVector SlopeGravity = FVector::VectorPlaneProject(Gravity, Support.ImpactNormal);
        OffRoadVelocity = FVector::VectorPlaneProject(OffRoadVelocity, Support.ImpactNormal);
        if (TianmenContact::ShouldSettleOnSlope(OffRoadVelocity.Size(), SlopeGravity.Size()))
        {
            OffRoadVelocity = FVector::ZeroVector;
        }
        else
        {
            OffRoadVelocity *= FMath::Max(0.0, 1.0 - 1.35 * DeltaSeconds);
            Location += (OffRoadVelocity + SlopeGravity * (0.5 * DeltaSeconds)) * DeltaSeconds;
            OffRoadVelocity = (OffRoadVelocity + SlopeGravity * DeltaSeconds).GetClampedToMaxSize(740.0);
        }
    }
    else
    {
        TravelSupport = ETravelSupport::Airborne;
        Location = Current + OffRoadVelocity * DeltaSeconds;
        Location.Z = Current.Z + TianmenContact::VerticalDistance(OffRoadVelocity.Z, DeltaSeconds);
        OffRoadVelocity += Gravity * DeltaSeconds;
    }

    FHitResult Hit;
    if (SweepChassis(*this, *Chassis, Current, Location, Facing, Hit))
    {
        const AActor* Blocker = Hit.GetActor();
        if (IsSupportingHit(Hit))
        {
            const bool bDepartingDeck = Blocker->ActorHasTag(RoadSupport) && DepartureHeightCm - Current.Z < 180.0;
            const bool bLanding = !bWasSupported && !bDepartingDeck;
            if (bLanding)
            {
                RegisterImpact(Hit, OffRoadVelocity);
            }
            SetActorLocation(SlideAtContact(*this, *Chassis, Current, Location, Facing, Hit), false);
            const double IncomingVerticalSpeed = OffRoadVelocity.Z;
            OffRoadVelocity = FVector::VectorPlaneProject(OffRoadVelocity, Hit.ImpactNormal);
            if (bLanding)
            {
                // A body landing on uneven rock loses energy to the impact before a slope slide.
                OffRoadVelocity *= 0.45;
                UE_LOG(LogTemp, Display, TEXT("Off-road landing on %s: normal %s, vertical speed %.1f -> %.1f cm/s"),
                    ContactName(Blocker), *Hit.ImpactNormal.ToCompactString(), IncomingVerticalSpeed, OffRoadVelocity.Z);
            }
            // A trailing corner can rest on the old deck briefly without reattaching to the road.
            TravelSupport = bDepartingDeck ? ETravelSupport::Airborne : ETravelSupport::Slope;
        }
        else
        {
            RegisterImpact(Hit, OffRoadVelocity);
            if (!Hit.bStartPenetrating)
            {
                SetActorLocation(FMath::Lerp(Current, Location, FMath::Max(0.0, double(Hit.Time) - 0.02)), false);
            }
            UE_LOG(LogTemp, Display, TEXT("Off-road travel stopped on %s (%s), normal %s, drop %.1f cm, initial overlap %d"),
                ContactName(Blocker), *GetNameSafe(Blocker), *Hit.ImpactNormal.ToCompactString(),
                DepartureHeightCm - GetActorLocation().Z, Hit.bStartPenetrating);
            Obstacle = FString::Printf(TEXT("%s stopped the truck. Press R to reset."), ContactName(Blocker));
            TravelSupport = ETravelSupport::Stopped;
        }
    }
    else if (bWasSupported && FindHullSupport(*this, *Chassis, Location, Facing, Support))
    {
        // Follow the same hull surface that stopped the fall. A point ray below the center may miss it.
        const FRotator SurfaceRotation = FRotationMatrix::MakeFromZX(Support.ImpactNormal, Facing.Vector()).Rotator();
        const FRotator Aligned = FMath::RInterpConstantTo(Facing, SurfaceRotation, DeltaSeconds, 32.0);
        const bool bCanAlign = FindHullSupport(*this, *Chassis, Location, Aligned, Hit) && !Hit.bStartPenetrating;
        const FHitResult& Contact = bCanAlign ? Hit : Support;
        if (!Contact.bStartPenetrating)
        {
            Location = Contact.Location + Contact.ImpactNormal * 0.8;
        }
        SetActorLocationAndRotation(Location, bCanAlign ? Aligned : Facing, false);
        OffRoadVelocity = FVector::VectorPlaneProject(OffRoadVelocity, Contact.ImpactNormal);
    }
    else
    {
        SetActorLocation(Location, false);
        TravelSupport = ETravelSupport::Airborne;
    }

    if (DepartureHeightCm - GetActorLocation().Z >= MaxFallFromRoadCm)
    {
        TravelSupport = ETravelSupport::Stopped;
        Obstacle = TEXT("Off the road. Press R to reset.");
    }
    if (TravelSupport == ETravelSupport::Stopped)
    {
        SpeedCmPerSecond = 0.0;
        OffRoadVelocity = FVector::ZeroVector;
    }
    else
    {
        SpeedCmPerSecond = OffRoadVelocity.Size2D();
        if (ImpactCooldown <= 0.0)
        {
            if (TravelSupport == ETravelSupport::Slope)
            {
                Obstacle = OffRoadVelocity.IsNearlyZero(3.0) ? TEXT("Resting on slope. Press R to reset.") : TEXT("Sliding off the road");
            }
            else
            {
                Obstacle = TEXT("Falling");
            }
        }
    }
    return true;
}
