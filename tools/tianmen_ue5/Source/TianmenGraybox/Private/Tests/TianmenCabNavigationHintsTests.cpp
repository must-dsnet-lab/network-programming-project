#include "../TianmenCabNavigationHints.h"

#if WITH_DEV_AUTOMATION_TESTS
#include "../TianmenDriveModel.h"
#include "Misc/AutomationTest.h"

using namespace TianmenCabDisplays;

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FTianmenNavigationHintsTest, "Tianmen.CabScreens.NavigationHints",
    EAutomationTestFlags::EditorContext | EAutomationTestFlags::ClientContext | EAutomationTestFlags::EngineFilter)

bool FTianmenNavigationHintsTest::RunTest(const FString& Parameters)
{
    FRoute Route;
    Route.Samples = {
        {0.0, FVector(0, 0, 0)},
        {100.0, FVector(10000, 0, 0)},
        {200.0, FVector(10000, 10000, 0)},
        {340.0, FVector(0, 0, 600)},
        {440.0, FVector(10000, 0, 600)},
    };
    Route.Bays = {{52.0, 65.0}, {4.0, 8.0}};
    constexpr double ChassisHeight = TianmenDrive::BodyCenterHeightCm;
    const FVector Ego(1000.0, 0.0, ChassisHeight);
    const TArray<FVector> Locations = {
        FVector(900.0, 0.0, ChassisHeight),          // Behind ego.
        FVector(2800.0, 0.0, ChassisHeight + 600.0), // On the upper pass.
        FVector(3500.0, 650.0, ChassisHeight),       // Parked beside the lane.
        FVector(4800.0, 0.0, ChassisHeight),
    };
    const FNavigationHints Ahead = FindNavigationHints(Route, Ego, FVector2D(1.0, 0.0), Locations);
    TestEqual(TEXT("Arrows follow increasing road chainage when driving uphill"), Ahead.RoadDirection, 1);
    TestEqual(TEXT("The next truck is found along the same pass"), Ahead.VehicleM.Get(-1), 25);
    TestEqual(TEXT("The distance ends at the first bay entrance"), Ahead.BayM.Get(-1), 42);
    TestFalse(TEXT("An unassigned bay does not trigger a prompt"),
        FindNavigationHints(Route, Ego, FVector2D(1.0, 0.0), Locations, 6.0).BayM.IsSet());
    TestEqual(TEXT("Assigned bay uses the approach edge"),
        FindNavigationHints(Route, Ego, FVector2D(1.0, 0.0), Locations, 57.0).BayM.Get(-1), 42);
    TestTrue(TEXT("A sharp bend begins before its corner"),
        Ahead.BendM.Get(-1) > 70 && Ahead.BendM.Get(-1) < 90);
    const FNavigationHints Downhill = FindNavigationHints(Route, Ego, FVector2D(-1.0, 0.0), Locations);
    TestEqual(TEXT("Arrows reverse with travel direction"), Downhill.RoadDirection, -1);
    TestEqual(TEXT("Travel in the reverse route direction uses the other bay edge"), Downhill.BayM.Get(-1), 2);
    TestEqual(TEXT("A vehicle in front of the reversed heading is still found"), Downhill.VehicleM.Get(-1), 1);
    TestFalse(TEXT("A bend behind the driver is omitted"), Downhill.BendM.IsSet());

    const TArray<FVector> OffRoute = {
        FVector(1200.0, 1500.0, ChassisHeight),
        FVector(1700.0, 0.0, ChassisHeight + 5000.0),
    };
    TestFalse(TEXT("Vehicles detached from the road surface do not warn"),
        FindNavigationHints(Route, Ego, FVector2D(1.0, 0.0), OffRoute).VehicleM.IsSet());
    return true;
}
#endif
