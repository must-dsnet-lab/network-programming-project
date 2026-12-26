#include "../TianmenDriveModel.h"

#if WITH_DEV_AUTOMATION_TESTS
#include "Components/BoxComponent.h"
#include "GameFramework/GameModeBase.h"
#include "GameFramework/WorldSettings.h"
#include "Misc/AutomationTest.h"
#include "Tests/AutomationCommon.h"

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FTianmenChaosProbe, "Tianmen.Physics.ChaosProbe",
    EAutomationTestFlags::EditorContext | EAutomationTestFlags::ClientContext | EAutomationTestFlags::EngineFilter)

bool FTianmenChaosProbe::RunTest(const FString& Parameters)
{
    // A transient world with no project pawn, road assets or delivery side effects.
    // This tests Chaos contact mechanics, not a suspension or a Chaos Vehicles drivetrain.
    FTestWorldWrapper Sandbox;
    if (!Sandbox.CreateTestWorld(EWorldType::Game))
    {
        Sandbox.ForwardErrorMessages(this);
        return false;
    }
    UWorld* World = Sandbox.GetTestWorld();
    // CreateWorld enables scene queries but disables simulation by default.
    World->bShouldSimulatePhysics = true;
    World->GetWorldSettings()->DefaultGameMode = AGameModeBase::StaticClass();
    if (!Sandbox.BeginPlayInTestWorld())
    {
        Sandbox.ForwardErrorMessages(this);
        return false;
    }

    const FVector Half(TianmenDrive::TwinTruck.BodyLengthCm * 0.5,
        TianmenDrive::TwinTruck.BodyWidthCm * 0.5, TianmenDrive::BodyCenterHeightCm);
    constexpr float MassKg = 15000.f + 8000.f; // Loaded Python baseline, engine's default contact material.
    constexpr double Speed = 14.0 / 0.036;
    constexpr double WallGap = 50.0;
    constexpr double Drop = 2400.0;
    const auto Box = [World](const FVector& Extent, const FVector& Center, const FRotator& Rotation, bool bDynamic)
    {
        AActor* Owner = World->SpawnActor<AActor>();
        UBoxComponent* Shape = NewObject<UBoxComponent>(Owner);
        Owner->SetRootComponent(Shape);
        Shape->InitBoxExtent(Extent);
        Shape->SetWorldLocationAndRotation(Center, Rotation);
        Shape->SetMobility(bDynamic ? EComponentMobility::Movable : EComponentMobility::Static);
        Shape->SetCollisionEnabled(ECollisionEnabled::QueryAndPhysics);
        Shape->SetCollisionObjectType(bDynamic ? ECC_PhysicsBody : ECC_WorldStatic);
        Shape->SetCollisionResponseToAllChannels(ECR_Block);
        Shape->SetGenerateOverlapEvents(false);
        Shape->RegisterComponent();
        return Shape;
    };

    struct FLane
    {
        const TCHAR* Label;
        double Grade;
        UBoxComponent* Body = nullptr;
        FVector Start = FVector::ZeroVector;
        FVector Forward = FVector::ForwardVector;
        double MaxAdvance = 0;
        double MaxDrop = 0;
        double PeakTilt = 0;
    };
    FLane Flat{TEXT("flat"), 0}, Uphill{TEXT("up"), 0.08}, Downhill{TEXT("down"), -0.08};
    FLane Wall{TEXT("wall"), 0}, Cliff{TEXT("edge"), 0}, Rest{TEXT("rest"), 0};
    FLane* Lanes[] = {&Flat, &Uphill, &Downhill, &Wall, &Cliff, &Rest};
    int32 Index = 0;
    for (FLane* Lane : Lanes)
    {
        const FVector Origin(0, 2500.0 * Index++, 0);
        const FRotator Angle(FMath::RadiansToDegrees(FMath::Atan(Lane->Grade)), 0, 0);
        Lane->Forward = Angle.Vector();
        if (Lane == &Cliff)
        {
            // Start the centre of mass 30 cm before the lip, with the front unsupported.
            Box(FVector(5000, 600, 50), Origin + FVector(-4970, 0, -50), Angle, false);
            Box(FVector(5000, 600, 50), Origin + FVector(0, 0, -Drop - 50), Angle, false);
        }
        else
        {
            Box(FVector(5000, 600, 50), Origin + Angle.RotateVector(FVector(0, 0, -50)), Angle, false);
        }
        if (Lane == &Wall)
        {
            Box(FVector(50, 600, 250), Origin + FVector(Half.X + WallGap + 50, 0, 250), Angle, false);
        }
        Lane->Start = Origin + Angle.RotateVector(FVector(0, 0, Half.Z + (Lane == &Rest ? 20 : 1)));
        Lane->Body = Box(Half, Lane->Start, Angle, true);
        Lane->Body->SetSimulatePhysics(true);
        Lane->Body->SetMassOverrideInKg(NAME_None, MassKg);
        Lane->Body->SetLinearDamping(0.f);
        if (!TestTrue(TEXT("Box is simulated"), Lane->Body->IsSimulatingPhysics()))
        {
            return false;
        }
        if (Lane != &Rest)
        {
            Lane->Body->SetPhysicsLinearVelocity(Lane->Forward * Speed);
        }
    }

    UE_LOG(LogTemp, Display, TEXT("TIANMEN_CHAOS_PROBE half_cm=(%.3f,%.3f,%.3f) mass_kg=%.1f gravity_z=%.3f step_s=%.8f"),
        Half.X, Half.Y, Half.Z, Flat.Body->GetMass(), World->GetGravityZ(), TianmenDrive::FixedStepSeconds);
    constexpr int32 Steps = static_cast<int32>(3.0 / TianmenDrive::FixedStepSeconds + 0.5);
    for (int32 Frame = 1; Frame <= Steps; ++Frame)
    {
        if (!Sandbox.TickTestWorld(static_cast<float>(TianmenDrive::FixedStepSeconds)))
        {
            Sandbox.ForwardErrorMessages(this);
            return false;
        }
        for (FLane* Lane : Lanes)
        {
            const FVector Offset = Lane->Body->GetComponentLocation() - Lane->Start;
            const FVector Velocity = Lane->Body->GetPhysicsLinearVelocity();
            if (Offset.ContainsNaN() || Velocity.ContainsNaN() || Lane->Body->GetComponentQuat().ContainsNaN())
            {
                AddError(FString::Printf(TEXT("%s became non-finite on tick %d"), Lane->Label, Frame));
                return false;
            }
            const double Advance = FVector::DotProduct(Offset, Lane->Forward);
            Lane->MaxAdvance = FMath::Max(Lane->MaxAdvance, Advance);
            Lane->MaxDrop = FMath::Max(Lane->MaxDrop, -Offset.Z);
            const double Tilt = FMath::RadiansToDegrees(FMath::Acos(Lane->Body->GetUpVector().Z));
            Lane->PeakTilt = FMath::Max(Lane->PeakTilt, Tilt);
            if (Frame % (Steps / 3) == 0)
            {
                UE_LOG(LogTemp, Display, TEXT("TIANMEN_CHAOS_PROBE case=%s tick=%d grade=%.2f along_cm=%.3f dz_cm=%.3f speed_kmh=%.3f peak_along_cm=%.3f peak_drop_cm=%.3f peak_tilt_deg=%.3f"),
                    Lane->Label, Frame, Lane->Grade, Advance, Offset.Z, Velocity.Size() * 0.036,
                    Lane->MaxAdvance, Lane->MaxDrop, Lane->PeakTilt);
            }
        }
    }

    TestTrue(TEXT("Resting box settles on the slab"), FMath::Abs(Rest.Body->GetComponentLocation().Z - Half.Z) < 2.0);
    TestTrue(TEXT("Open road clears wall station"), Flat.MaxAdvance > WallGap + 10);
    TestTrue(TEXT("Wall arrests advance at contact"), Wall.MaxAdvance > WallGap - 10 && Wall.MaxAdvance < WallGap + 10);
    TestTrue(TEXT("Slope changes slide distance in the expected direction"),
        Uphill.MaxAdvance < Flat.MaxAdvance && Flat.MaxAdvance < Downhill.MaxAdvance);
    TestTrue(TEXT("Unsupported body clears lip and falls"), Cliff.MaxAdvance > Half.X && Cliff.MaxDrop > Drop - Half.X);
    TestTrue(TEXT("Lower slab catches the body"), Cliff.MaxDrop < Drop + 25);
    return !HasAnyErrors();
}

#endif
