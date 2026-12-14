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
    TestFalse(TEXT("Free driving has no assigned bay"), Ahead.bAssignedBay);
    TestEqual(TEXT("An ordinary bay still appears after the assigned one"),
        FindNavigationHints(Route, Ego, FVector2D(1.0, 0.0), Locations, 6.0).BayM.Get(-1), 42);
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

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FTianmenBayPreviewTest, "Tianmen.CabScreens.BayPreview",
    EAutomationTestFlags::EditorContext | EAutomationTestFlags::ClientContext | EAutomationTestFlags::EngineFilter)

bool FTianmenBayPreviewTest::RunTest(const FString& Parameters)
{
    FRoute Route;
    Route.Samples = {{0.0, FVector::ZeroVector}, {800.0, FVector(80000, 0, 0)}};
    // The task bay is farther away than an ordinary bay on each approach.
    Route.Bays = {{383, 417}, {280, 314}, {486, 520}};
    constexpr double Z = TianmenDrive::BodyCenterHeightCm;
    const TArray<FVector> Locations = {FVector(30000, 0, Z), FVector(50000, 0, Z)};
    const auto Ahead = [&](double AtM, double Direction)
    {
        return FindNavigationHints(Route, FVector(AtM * 100.0, 0, Z), FVector2D(Direction, 0), Locations, 400.0);
    };
    const auto Up = Ahead(0, 1);
    const auto Down = Ahead(800, -1);
    TestEqual(TEXT("Earlier uphill vehicle preview"), Up.VehicleM.Get(-1), 300);
    TestEqual(TEXT("Earlier downhill vehicle preview"), Down.VehicleM.Get(-1), 300);
    TestEqual(TEXT("Uphill sees the lower ordinary entrance"), Up.BayM.Get(-1), 280);
    TestEqual(TEXT("Downhill sees the upper ordinary entrance"), Down.BayM.Get(-1), 280);
    TestFalse(TEXT("Ordinary bays have no task label"), Up.bAssignedBay || Down.bAssignedBay);
    TestEqual(TEXT("Inside the ordinary bay the distance is zero"), Ahead(297, 1).BayM.Get(-1), 0);
    TestEqual(TEXT("After leaving, the task bay becomes nearest"), Ahead(315, 1).BayM.Get(-1), 68);
    TestEqual(TEXT("After leaving downhill the other edge is used"), Ahead(485, -1).BayM.Get(-1), 68);
    TestTrue(TEXT("Only the selected bay has a task label"), Ahead(315, 1).bAssignedBay && Ahead(485, -1).bAssignedBay);
    TestFalse(TEXT("Passed bays are not announced again"), Ahead(521, 1).BayM.IsSet());
    Route.Bays = {{383, 417}};
    const TArray<FVector> FarTraffic = {FVector(35000, 0, Z)};
    const auto Far = FindNavigationHints(Route, FVector(0, 0, Z), FVector2D(1, 0), FarTraffic, 400.0);
    TestFalse(TEXT("No distant traffic or bay preview"), Far.VehicleM.IsSet() || Far.BayM.IsSet() || Far.bAssignedBay);
    return true;
}
#endif
