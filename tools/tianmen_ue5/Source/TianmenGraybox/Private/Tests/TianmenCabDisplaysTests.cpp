#include "../TianmenCabDisplays.h"

#if WITH_DEV_AUTOMATION_TESTS
#include "Misc/AutomationTest.h"

using namespace TianmenCabDisplays;

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FTianmenCabTaskGearLabelTest, "Tianmen.CabScreens.TaskGearLabel",
    EAutomationTestFlags::EditorContext | EAutomationTestFlags::ClientContext | EAutomationTestFlags::EngineFilter)

bool FTianmenCabTaskGearLabelTest::RunTest(const FString& Parameters)
{
    FVehicleView Vehicle;
    TestEqual(TEXT("Unparked at rest shows the current forward state"), TaskGearLabel(Vehicle, true),
        FString(TEXT("D 前进")));
    Vehicle.bReverse = true;
    TestEqual(TEXT("Reverse groups the letter with the Chinese state"), TaskGearLabel(Vehicle, true),
        FString(TEXT("R 倒车")));
    Vehicle.bParked = true;
    TestEqual(TEXT("The parking brake takes precedence"), TaskGearLabel(Vehicle, true), FString(TEXT("P 驻车")));
    TestEqual(TEXT("The English fallback preserves the gear state"), TaskGearLabel(Vehicle, false), FString(TEXT("P PARK")));
    return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FTianmenCabRouteDataTest, "Tianmen.CabScreens.RouteData",
    EAutomationTestFlags::EditorContext | EAutomationTestFlags::ClientContext | EAutomationTestFlags::EngineFilter)

bool FTianmenCabRouteDataTest::RunTest(const FString& Parameters)
{
    const FString Source = TEXT(R"({
        "schema_version":1,"origin_rover_m":[5,7,11],
        "road_samples":[
            {"s_m":0,"center_m":[5,7,11]},
            {"s_m":20,"center_m":[6,9,14]}
        ],
        "stations":[{"id":"short","name":"Supply","station_m":10}],
        "bays":[{"zone_m":[5,15]},{"zone_m":[16,14]}]
    })");
    FRoute Route;
    if (!TestTrue(TEXT("The schema-v1 route loads"), ParseRouteJson(Source, Route)))
    {
        return false;
    }
    if (!TestEqual(TEXT("Road sample count"), Route.Samples.Num(), 2)
        || !TestEqual(TEXT("Station count"), Route.Stations.Num(), 1)
        || !TestEqual(TEXT("Only the valid bay interval is loaded"), Route.Bays.Num(), 1))
    {
        return false;
    }
    TestTrue(TEXT("Rover meters use Unreal centimeter scale and opposite Y"),
        Route.Samples[1].LocationCm.Equals(FVector(100, -200, 300)));
    TestTrue(TEXT("Station interpolates its real road chainage"),
        Route.Stations[0].LocationCm.Equals(FVector(50, -100, 150)));
    TestEqual(TEXT("Bay entrance follows exported road chainage"), Route.Bays[0].StartM, 5.0);
    TestEqual(TEXT("Bay bounds support approach from both directions"), Route.Bays[0].EndM, 15.0);
    TestFalse(TEXT("A partial malformed map is rejected"), ParseRouteJson(TEXT("{}"), Route));
    TestTrue(TEXT("Malformed map cannot leave stale locations"),
        Route.Samples.IsEmpty() && Route.Stations.IsEmpty() && Route.Bays.IsEmpty());
    return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FTianmenCabNavigationHeadingTest, "Tianmen.CabScreens.NavigationHeading",
    EAutomationTestFlags::EditorContext | EAutomationTestFlags::ClientContext | EAutomationTestFlags::EngineFilter)

bool FTianmenCabNavigationHeadingTest::RunTest(const FString& Parameters)
{
    const FVector Origin(200, 500, 1000);
    const FVector Point(300, 700, 1600);
    TestTrue(TEXT("North-up heading puts vehicle-forward points up screen"),
        ProjectRelativeCm(Point, Origin, FVector2D(1, 0)).Equals(FVector2D(200, -100)));
    TestTrue(TEXT("Heading +Y rotates the same point into the new driver frame"),
        ProjectRelativeCm(Point, Origin, FVector2D(0, 1)).Equals(FVector2D(-100, -200)));
    TestTrue(TEXT("Elevation never offsets the local vehicle marker"),
        ProjectRelativeCm(Origin + FVector(0, 0, 400), Origin, FVector2D(0, 1)).IsNearlyZero());
    return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FTianmenCabNavigationRoadFocusTest, "Tianmen.CabScreens.NavigationRoadFocus",
    EAutomationTestFlags::EditorContext | EAutomationTestFlags::ClientContext | EAutomationTestFlags::EngineFilter)

bool FTianmenCabNavigationRoadFocusTest::RunTest(const FString& Parameters)
{
    FRoute Route;
    Route.Samples = {
        {25.0, FVector(32, 80, 1120)},
        {180.0, FVector(1800, 5300, 2200)},
        {332.0, FVector(34, 82, 4720)},
    };
    TestEqual(TEXT("Lower hairpin stays focused when two passes share the same map point"),
        FindNearestRoadChainageM(Route, FVector(34, 82, 1450)), 25.0);
    TestEqual(TEXT("The upper pass focuses the upper chainage"),
        FindNearestRoadChainageM(Route, FVector(32, 80, 5020)), 332.0);
    return true;
}
#endif
