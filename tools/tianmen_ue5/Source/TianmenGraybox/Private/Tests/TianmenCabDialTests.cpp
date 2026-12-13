#include "../TianmenCabDial.h"

#if WITH_DEV_AUTOMATION_TESTS
#include "Math/RotationMatrix.h"
#include "Misc/AutomationTest.h"

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FTianmenCabDialOrientationTest, "Tianmen.Cab.DialOrientation",
    EAutomationTestFlags::EditorContext | EAutomationTestFlags::ClientContext | EAutomationTestFlags::EngineFilter)

bool FTianmenCabDialOrientationTest::RunTest(const FString& Parameters)
{
    const FQuat DriverFacingDial = FRotationMatrix::MakeFromXZ(
        FVector(-0.901523, 0.0, 0.432731), FVector::UpVector).ToQuat();
    const auto Pointer = [&DriverFacingDial](double Fraction)
    {
        return DriverFacingDial.RotateVector(TianmenCabDial::Orientation(Fraction).RotateVector(FVector::UpVector));
    };
    TestTrue(TEXT("Zero speed points to the left-hand minimum"), Pointer(0.0).Y < -0.7);
    TestTrue(TEXT("Maximum speed points to the right-hand maximum"), Pointer(1.0).Y > 0.7);
    TestTrue(TEXT("Negative steering points left from the driver's seat"), Pointer(0.375).Y < -0.4);
    TestTrue(TEXT("Positive steering points right from the driver's seat"), Pointer(0.625).Y > 0.4);
    TestTrue(TEXT("Centered steering points to the top center"),
        Pointer(0.5).Equals(DriverFacingDial.RotateVector(FVector::UpVector)));
    TestTrue(TEXT("Values outside the face clamp to the printed end tick"),
        Pointer(-1.0).Equals(Pointer(0.0)) && Pointer(2.0).Equals(Pointer(1.0)));
    return true;
}
#endif
