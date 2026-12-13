#include "../TianmenCabDisplays.h"

#if WITH_DEV_AUTOMATION_TESTS
#include "../TianmenDeliveryLink.h"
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

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FTianmenCabDeliveryTaskTest, "Tianmen.CabScreens.DeliveryTask",
    EAutomationTestFlags::EditorContext | EAutomationTestFlags::ClientContext | EAutomationTestFlags::EngineFilter)

bool FTianmenCabDeliveryTaskTest::RunTest(const FString& Parameters)
{
    FTianmenDeliveryFrame Frame;
    Frame.A.bLoaded = true;
    Frame.Phase = TEXT("waiting");
    auto Task = DeliveryTask(Frame, true);
    TestEqual(TEXT("Short trip destination"), Task.Destination, FString(TEXT("山顶工程站")));
    TestEqual(TEXT("Truck A starts loaded"), Task.Cargo, FString(TEXT("满载")));
    TestTrue(TEXT("Release the parking brake to start"), Task.NextStep.Contains(TEXT("P")));
    Frame.A.bParked = false;
    Frame.YieldingTruck = TEXT("A");
    TestTrue(TEXT("A enters the bay when selected"), DeliveryTask(Frame, true).NextStep.Contains(TEXT("入湾")));
    Frame.A.bParked = true;
    Frame.Phase = TEXT("passing");
    Frame.B.bParked = false;
    Frame.B.SpeedMps = 2.0;
    Task = DeliveryTask(Frame, true);
    TestTrue(TEXT("B motion and passing phase share a line"),
        Task.Teammate.Contains(TEXT("B 车行驶中")) && Task.Teammate.Contains(TEXT("会车中")));
    TestFalse(TEXT("Do not advise releasing P during a pass"), Task.NextStep.Contains(TEXT("P")));
    Frame.Phase = TEXT("ready_to_merge");
    TestTrue(TEXT("A can leave the bay"), DeliveryTask(Frame, true).NextStep.Contains(TEXT("出湾")));
    Frame.YieldingTruck = TEXT("B");
    Frame.Phase = TEXT("waiting");
    TestTrue(TEXT("A must wait for B"), DeliveryTask(Frame, true).NextStep.Contains(TEXT("等 B 车")));
    Frame.Phase = TEXT("ready_to_pass");
    TestTrue(TEXT("A can release P when B yields"), DeliveryTask(Frame, true).NextStep.Contains(TEXT("P")));

    Frame.Phase = TEXT("complete");
    TestFalse(TEXT("Old yielding role stops applying"), DeliveryTask(Frame, true).NextStep.Contains(TEXT("等 B 车")));
    Frame.A.bInZone = true;
    Frame.A.bParked = false;
    Frame.A.SpeedMps = 0.02;
    TestEqual(TEXT("Stop fully before offering P"), DeliveryTask(Frame, true).NextStep, FString(TEXT("制动停车")));
    Frame.A.SpeedMps = 0.0;
    TestEqual(TEXT("Park in the destination"), DeliveryTask(Frame, true).NextStep, FString(TEXT("P 驻车")));
    Frame.A.bParked = true;
    Task = DeliveryTask(Frame, true);
    TestTrue(TEXT("Unload highlight only after parking"), Task.bIsUnloadStep && Task.NextStep == TEXT("E 卸货"));
    Frame.A.bLoaded = false;
    Frame.A.bServiced = true;
    Task = DeliveryTask(Frame, true);
    TestFalse(TEXT("Never offer unloading twice"), Task.bIsUnloadStep);
    TestEqual(TEXT("Service complete"), Task.Cargo, FString(TEXT("已卸货")));
    TestTrue(TEXT("Wait for teammate"), Task.NextStep.Contains(TEXT("B")));
    Frame.B.bServiced = Frame.B.bLoaded = true;
    Frame.bDone = Frame.bSuccess = true;
    Task = DeliveryTask(Frame, true);
    TestTrue(TEXT("B service is visible"), Task.Teammate.Contains(TEXT("已装货")));
    TestEqual(TEXT("Success takes precedence"), Task.NextStep, FString(TEXT("运输完成")));
    Frame.bSuccess = false;
    TestEqual(TEXT("Failure and English fallback"), DeliveryTask(Frame, false).NextStep, FString(TEXT("DELIVERY FAILED")));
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
