#include "../TianmenCabDisplays.h"

#if WITH_DEV_AUTOMATION_TESTS
#include "../TianmenDeliveryLink.h"
#include "../TianmenDeliveryFeedback.h"
#include "Misc/AutomationTest.h"

using namespace TianmenCabDisplays;

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FTianmenLossToneTest, "Tianmen.CabScreens.LossTone",
    EAutomationTestFlags::EditorContext | EAutomationTestFlags::ClientContext | EAutomationTestFlags::EngineFilter)

bool FTianmenLossToneTest::RunTest(const FString& Parameters)
{
    FTianmenDeliveryFrame F;
    F.bShared = true;
    FTianmenDeliveryFeedback Events;
    F.Status = TEXT("host_offline");
    TestFalse(TEXT("Windows Wi-Fi panel has focus"), Events.Update(F, 0.0, false));
    TestTrue(TEXT("Visual warning remains immediate"), Events.SignalStep > 0);
    F.Status = TEXT("reset_required");
    TestFalse(TEXT("Mixer still muted"), Events.Update(F, 3.0, false));
    TestTrue(TEXT("Alert on return even after animation"), Events.Update(F, 3.1, true));
    F.Status = TEXT("retrying");
    Events.Update(F, 3.2, false);
    TestFalse(TEXT("Retry and focus changes do not repeat it"), Events.Update(F, 3.6, true));
    F.Status.Reset();
    Events.Update(F, 4.0);
    F.Status = TEXT("retrying");
    TestFalse(TEXT("A single late packet is silent"), Events.Update(F, 5.0));
    TestTrue(TEXT("Sustained guest loss sounds once"), Events.Update(F, 5.3));
    TestFalse(TEXT("No repeated chime"), Events.Update(F, 5.4));
    F.Status.Reset();
    Events.Update(F, 6.0);
    F.Status = TEXT("offline");
    TestFalse(TEXT("Defer guest alert while unfocused"), Events.Update(F, 7.0, false));
    F.Status.Reset();
    TestFalse(TEXT("Recovered before return"), Events.Update(F, 8.0));
    F.Status = TEXT("host_retry");
    TestFalse(TEXT("Another muted episode"), Events.Update(F, 9.0, false));
    F.bDone = true;
    TestFalse(TEXT("No stale sound on result"), Events.Update(F, 10.0));
    F.bDone = false;
    F.Status = TEXT("host_offline");
    TestTrue(TEXT("First loss before both drivers are ready"), Events.Update(F, 12.0));
    F.Status = TEXT("waiting");
    TestFalse(TEXT("Resumed lobby is silent"), Events.Update(F, 14.0));
    F.Status = TEXT("host_offline");
    TestTrue(TEXT("New loss while awaiting the guest"), Events.Update(F, 16.0));
    TestTrue(TEXT("Second loss restarts the visual warning"), Events.SignalStep > 0);
    F.Status = TEXT("paused");
    TestFalse(TEXT("Authority handoff stays quiet"), Events.Update(F, 16.1));
    F.Status = TEXT("reset_required");
    TestFalse(TEXT("Pending recovery is still the same episode"), Events.Update(F, 16.2));
    return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FTianmenFeedbackTest, "Tianmen.CabScreens.Feedback",
    EAutomationTestFlags::EditorContext | EAutomationTestFlags::ClientContext | EAutomationTestFlags::EngineFilter)

bool FTianmenFeedbackTest::RunTest(const FString& Parameters)
{
    FTianmenDeliveryFrame F;
    F.bShared = true;
    F.Status = TEXT("waiting");
    FTianmenDeliveryFeedback Events;
    TestFalse(TEXT("Lobby wait is silent"), Events.Update(F, 0.0));
    F.Status.Reset();
    F.A.Collisions = 2;
    Events.Update(F, 0.1);
    TestTrue(TEXT("No old impact on entry"), Events.Notice == EDriveNotice::None);
    F.A.Collisions++;
    Events.Update(F, 0.2);
    TestTrue(TEXT("New contact"), Events.Notice == EDriveNotice::Impact);
    F.Status = TEXT("host_offline");
    TestTrue(TEXT("One loss tone"), Events.Update(F, 0.3));
    TestTrue(TEXT("Signal starts immediately"), Events.SignalStep > 0 && Events.Notice == EDriveNotice::None);
    F.Status = TEXT("host_retry");
    TestFalse(TEXT("No second tone"), Events.Update(F, 1.4));
    TestTrue(TEXT("Still animating after one second"), Events.SignalStep > 0);
    F.Status = TEXT("reset_required");
    TestFalse(TEXT("No repeated alarm on reset"), Events.Update(F, 1.6));
    TestTrue(TEXT("Static warning after 1.2 s"), !Events.SignalStep && F.LinkLost() && !F.CanRetry());
    F.Status.Reset();
    F.A.Collisions++;
    Events.Update(F, 2.0);
    TestTrue(TEXT("Rejoin without stale impact"), Events.Notice == EDriveNotice::Online);
    FVehicleView View;
    const auto Restored = ApplyDeliveryFrame(F, View, &Events).HeadingColor();
    TestTrue(TEXT("Restoration is green"), Restored.G > 2.f * Restored.R && Restored.G > 1.5f * Restored.B);
    F.Peer = TEXT("offline");
    Events.Update(F, 4.0);
    TestTrue(TEXT("Partner only loss"), Events.Notice == EDriveNotice::PeerLost && !F.InputBlocked());
    F.Peer = TEXT("ai");
    Events.Update(F, 4.1);
    TestTrue(TEXT("AI is distinct from loss"), Events.Notice == EDriveNotice::AI);
    F.A.bServiced = true;
    Events.Update(F, 4.2);
    TestTrue(TEXT("Job success"), Events.Notice == EDriveNotice::Unloaded);
    Events.Update(F, 8.0);
    TestTrue(TEXT("No repeated toast"), Events.Notice == EDriveNotice::None);
    F.bDone = F.bSuccess = true;
    Events.Update(F, 9.0);
    TestTrue(TEXT("Settlement wins"), Events.Notice == EDriveNotice::Finished);
    F.bDone = F.bSuccess = F.A.bServiced = false;
    F.Peer.Reset();
    F.YieldingTruck = TEXT("A");
    F.Phase = TEXT("ready_to_merge");
    TestEqual(TEXT("Only the merging truck has clearance"), DeliveryTask(F, true).Heading(true), FString(TEXT("可并线")));
    TestFalse(TEXT("Clearance does not label the through truck"), DeliveryTask(F, true).Teammate.Contains(TEXT("可并线")));
    F.Status = TEXT("host_offline");
    TestFalse(TEXT("A stale merge cue is suppressed"), DeliveryTask(F, true).Heading(true).Contains(TEXT("并线")));
    F.Status.Reset();
    F.bPlayerB = true;
    TestFalse(TEXT("No clearance for truck B"), DeliveryTask(F, true).Heading(true).Contains(TEXT("并线")));
    TestTrue(TEXT("Through driver sees partner's clearance"), DeliveryTask(F, true).Teammate.Contains(TEXT("可并线")));
    FTianmenPedalGuard Guard;
    TestFalse(TEXT("Lost input"), Guard.Allow(false, true));
    TestFalse(TEXT("Held throttle cannot resume"), Guard.Allow(true, true));
    Guard.Allow(true, false);
    TestTrue(TEXT("New press after release"), Guard.Allow(true, true));
    return true;
}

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
    TestEqual(TEXT("Truck A starts loaded with cement"), Task.Cargo, FString(TEXT("袋装水泥 · 满载")));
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
    const auto Unload = Task.NextStepColor();
    TestTrue(TEXT("Unloading uses warm yellow"), Unload.R > 0.9f && Unload.G > 0.55f && Unload.B < 0.3f);
    Frame.A.bLoaded = false;
    Frame.A.bServiced = true;
    Task = DeliveryTask(Frame, true);
    TestFalse(TEXT("Never offer unloading twice"), Task.bIsUnloadStep);
    TestEqual(TEXT("Service complete"), Task.Cargo, FString(TEXT("袋装水泥 · 已卸货")));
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

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FTianmenCabDownhillTaskTest, "Tianmen.CabScreens.DownhillTask",
    EAutomationTestFlags::EditorContext | EAutomationTestFlags::ClientContext | EAutomationTestFlags::EngineFilter)

bool FTianmenCabDownhillTaskTest::RunTest(const FString& Parameters)
{
    FTianmenDeliveryFrame Frame;
    Frame.bPlayerB = true;
    Frame.A.bLoaded = true;
    Frame.A.bParked = false;
    Frame.A.SpeedMps = 3.0;
    Frame.Phase = TEXT("waiting");
    auto Task = DeliveryTask(Frame, true);
    TestEqual(TEXT("B returns to A's departure station"), Task.Destination, FString(TEXT("上段补给站")));
    TestEqual(TEXT("B starts empty"), Task.Cargo, FString(TEXT("袋装水泥 · 空载")));
    TestEqual(TEXT("Only B is parked"), Task.NextStep, FString(TEXT("P 解除驻车")));
    TestTrue(TEXT("A is the moving teammate"), Task.Teammate.Contains(TEXT("A 车行驶中")));
    FVehicleView View;
    ApplyDeliveryFrame(Frame, View);
    TestTrue(TEXT("B starts in P even while A is moving"), View.bParked && View.SpeedKmh == 0.0);
    Frame.B.bParked = false;
    TestEqual(TEXT("Drive downhill to load"), DeliveryTask(Frame, true).NextStep, FString(TEXT("驶往装货区")));
    TestEqual(TEXT("B needs a speed setting after releasing P"), ApplyDeliveryFrame(Frame, View).NextStep,
        FString(TEXT("TAP SHIFT TO SELECT SPEED")));
    Frame.B.bReversing = true;
    Frame.B.SpeedMps = 1.0;
    ApplyDeliveryFrame(Frame, View);
    TestEqual(TEXT("Reverse keeps B's speed magnitude"), View.SpeedKmh, 3.6);
    TestEqual(TEXT("B's reverse state wins over A's forward motion"), TaskGearLabel(View, true), FString(TEXT("R 倒车")));
    Frame.B.bReversing = false;
    Frame.B.SpeedMps = 0.0;

    Frame.YieldingTruck = TEXT("A");
    TestTrue(TEXT("B waits for A to enter the bay"), DeliveryTask(Frame, true).NextStep.Contains(TEXT("等 A 车")));
    Frame.Phase = TEXT("ready_to_pass");
    TestEqual(TEXT("B can pass A"), DeliveryTask(Frame, true).NextStep, FString(TEXT("低速会车")));
    Frame.YieldingTruck = TEXT("B");
    Frame.Phase = TEXT("waiting");
    TestTrue(TEXT("B must enter its assigned bay"), DeliveryTask(Frame, true).NextStep.Contains(TEXT("入湾")));
    Frame.B.bParked = true;
    Frame.Phase = TEXT("passing");
    TestEqual(TEXT("B stays parked until A clears"), DeliveryTask(Frame, true).NextStep, FString(TEXT("等 A 车通过")));
    Frame.Phase = TEXT("ready_to_merge");
    TestTrue(TEXT("B can leave the bay"), DeliveryTask(Frame, true).NextStep.Contains(TEXT("出湾")));

    Frame.Phase = TEXT("complete");
    Frame.B.bInZone = true;
    Frame.B.bParked = false;
    Frame.B.SpeedMps = 0.5;
    TestEqual(TEXT("Brake in B's destination"), DeliveryTask(Frame, true).NextStep, FString(TEXT("制动停车")));
    Frame.B.SpeedMps = 0.0;
    TestEqual(TEXT("Park B before service"), DeliveryTask(Frame, true).NextStep, FString(TEXT("P 驻车")));
    Frame.B.bParked = true;
    Task = DeliveryTask(Frame, true);
    TestEqual(TEXT("B loads instead of unloading"), Task.NextStep, FString(TEXT("E 装货")));
    TestFalse(TEXT("Loading is not highlighted as unloading"), Task.bIsUnloadStep);
    TestEqual(TEXT("English loading prompt"), DeliveryTask(Frame, false).NextStep, FString(TEXT("E LOAD")));
    Frame.B.bServiced = Frame.B.bLoaded = true;
    Task = DeliveryTask(Frame, true);
    TestEqual(TEXT("B cargo collected once"), Task.Cargo, FString(TEXT("袋装水泥 · 已装货")));
    TestEqual(TEXT("Wait for A's delivery"), Task.NextStep, FString(TEXT("等待 A 车卸货")));
    Frame.A.bServiced = true;
    Frame.A.bLoaded = false;
    Frame.bDone = Frame.bSuccess = true;
    Task = DeliveryTask(Frame, true);
    TestEqual(TEXT("A unloaded at the summit"), Task.Teammate, FString(TEXT("A 车已卸货")));
    TestEqual(TEXT("Both roles settled"), Task.NextStep, FString(TEXT("运输完成")));
    return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FTianmenBayInstructionTest, "Tianmen.CabScreens.BayInstructions",
    EAutomationTestFlags::EditorContext | EAutomationTestFlags::ClientContext | EAutomationTestFlags::EngineFilter)

bool FTianmenBayInstructionTest::RunTest(const FString& Parameters)
{
    FTianmenDeliveryFrame Frame;
    Frame.Phase = TEXT("waiting");
    Frame.BayCenterM = 4800.0;
    Frame.A.StationM = 4763.0;
    Frame.B.StationM = 4837.0;
    Frame.A.bParked = Frame.B.bParked = false;
    const auto Regular = DeliveryTask(Frame, true).NextStepColor();
    TestTrue(TEXT("Regular directions use warm yellow"), Regular.R > 0.9f && Regular.G > 0.55f && Regular.B < 0.3f);
    for (const bool bPlayerB : {false, true})
    {
        Frame.bPlayerB = bPlayerB;
        Frame.YieldingTruck.Reset();
        TestFalse(TEXT("Approach alone cannot order bay entry"),
            DeliveryTask(Frame, true).NextStep.Contains(TEXT("入湾")));
        Frame.YieldingTruck = bPlayerB ? TEXT("A") : TEXT("B");
        TestTrue(TEXT("Waiting for a teammate stays yellow"), DeliveryTask(Frame, true).NextStepColor().Equals(Regular));
        TestFalse(TEXT("The other driver entering must not look like our own order"),
            DeliveryTask(Frame, true).NextStep.Contains(TEXT("入湾")));
        Frame.YieldingTruck = bPlayerB ? TEXT("B") : TEXT("A");
        const auto Red = DeliveryTask(Frame, true).NextStepColor();
        TestTrue(TEXT("Mandatory bay entry uses bright red"), Red.R > 0.9f && Red.G < 0.15f && Red.B < 0.15f);
        TestTrue(TEXT("The fallback uses the same warning color"), DeliveryTask(Frame, false).NextStepColor().Equals(Red));
        TestTrue(TEXT("Only the assigned driver receives the mandatory instruction"),
            DeliveryTask(Frame, true).NextStep.StartsWith(TEXT("必须入湾")));
        auto& Driver = bPlayerB ? Frame.B : Frame.A;
        auto& Other = bPlayerB ? Frame.A : Frame.B;
        Driver.bParked = true;
        TestTrue(TEXT("An assigned truck parked early must still enter"), DeliveryTask(Frame, true).NextStepColor().Equals(Red));
        TestTrue(TEXT("A parked driver still needs to release P and enter"),
            DeliveryTask(Frame, true).NextStep.Contains(TEXT("必须入湾")));
        for (const TCHAR* Phase : {TEXT("ready_to_pass"), TEXT("passing"), TEXT("ready_to_merge"),
            TEXT("complete"), TEXT("aborted")})
        {
            Frame.Phase = Phase;
            TestTrue(TEXT("Entry warning clears when the phase changes"), DeliveryTask(Frame, true).NextStepColor().Equals(Regular));
            TestFalse(TEXT("No repeated entry during or after a pass"),
                DeliveryTask(Frame, true).NextStep.Contains(TEXT("入湾")));
        }
        Frame.Phase = TEXT("waiting");
        Frame.bDone = true;
        TestTrue(TEXT("An ended run cancels entry"), DeliveryTask(Frame, true).NextStepColor().Equals(Regular));
        Frame.bDone = false;
        Driver.bInZone = true;
        TestTrue(TEXT("Service takes precedence"), DeliveryTask(Frame, true).NextStepColor().Equals(Regular));
        Driver.bInZone = false;
        Driver.bParked = false;
        Other.bServiced = true;
        TestFalse(TEXT("A teammate already at its destination cancels stale bay orders"),
            DeliveryTask(Frame, true).NextStep.Contains(TEXT("入湾")));
        Other.bServiced = false;
    }
    return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FTianmenDeliveryItineraryTest, "Tianmen.CabScreens.Itinerary",
    EAutomationTestFlags::EditorContext | EAutomationTestFlags::ClientContext | EAutomationTestFlags::EngineFilter)

bool FTianmenDeliveryItineraryTest::RunTest(const FString& Parameters)
{
    FTianmenDeliveryFrame Frame;
    Frame.bPlayerB = true;
    Frame.Route = TEXT("medium");
    Frame.Difficulty = TEXT("hard");
    Frame.StartM = 4075;
    Frame.EndM = 5950;
    Frame.BayCenterM = 4800;
    Frame.B.Health = 23.5;
    FVehicleView Vehicle;
    ApplyDeliveryFrame(Frame, Vehicle);
    TestTrue(TEXT("Highlight this leg only"), Vehicle.OnLeg(4100) && !Vehicle.OnLeg(4000) && !Vehicle.OnLeg(5960));
    TestEqual(TEXT("Navigation gets selected bay"), Vehicle.BayCenterM, 4800.0);
    auto Task = DeliveryTask(Frame, true);
    TestEqual(TEXT("Transfer depot"), Task.Destination, FString(TEXT("山腰转运站")));
    TestEqual(TEXT("B collects pipes"), Task.Cargo, FString(TEXT("成捆钢管 · 空载")));
    TestEqual(TEXT("Hard medium trip"), Task.TripLabel, FString(TEXT("中途 · 困难")));
    TestTrue(TEXT("Driver's durability"), Task.bLowHealth && Task.Durability.Contains(TEXT("23.5%")));
    Frame.Route = TEXT("long");
    Frame.Difficulty = TEXT("easy");
    Task = DeliveryTask(Frame, true);
    TestEqual(TEXT("Long depot"), Task.Destination, FString(TEXT("山脚总站")));
    TestEqual(TEXT("Easy long trip"), Task.TripLabel, FString(TEXT("长途 · 简单")));
    Frame.bPlayerB = false;
    Frame.A.bLoaded = true;
    TestEqual(TEXT("A carries gravel"), DeliveryTask(Frame, true).Cargo, FString(TEXT("碎石 · 满载")));
    Frame.bDone = true;
    Frame.Reason = TEXT("fall");
    Frame.FallingTruck = TEXT("B");
    TestEqual(TEXT("Other truck fell"), DeliveryTask(Frame, true).NextStep, FString(TEXT("B 车坠落")));
    Frame.Reason = TEXT("damage");
    TestEqual(TEXT("Damage failure"), DeliveryTask(Frame, true).NextStep, FString(TEXT("车辆耐久耗尽")));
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
IMPLEMENT_SIMPLE_AUTOMATION_TEST(FTianmenSharedTaskTest, "Tianmen.CabScreens.SharedTask",
    EAutomationTestFlags::EditorContext | EAutomationTestFlags::ClientContext | EAutomationTestFlags::EngineFilter)

bool FTianmenSharedTaskTest::RunTest(const FString& Parameters)
{
    FTianmenDeliveryFrame State;
    State.bShared = true;
    State.YieldingTruck = TEXT("A");
    State.Phase = TEXT("waiting");
    State.Status = TEXT("waiting");
    using TianmenCabDisplays::DeliveryTask;
    TestEqual(TEXT("No stale instructions before both connect"), DeliveryTask(State, true).NextStep, FString(TEXT("等待队友")));
    State.Status = TEXT("reconnecting");
    TestTrue(TEXT("Room interruption overrides the previous order"), DeliveryTask(State, true).NextStep.Contains(TEXT("中断")));
    TestTrue(TEXT("A key is shown in the cab"), DeliveryTask(State, true).NextStep.Contains(TEXT("R")));
    TestEqual(TEXT("No stale passing cue while disconnected"), DeliveryTask(State, true).Teammate, FString(TEXT("暂无数据")));
    TianmenCabDisplays::FVehicleView Stopped;
    State.A.bParked = false;
    State.YieldingTruck.Reset();
    TestTrue(TEXT("Zero-speed hint does not overwrite retry"), TianmenCabDisplays::ApplyDeliveryFrame(State, Stopped).NextStep.Contains(TEXT("RETRY")));
    State.YieldingTruck = TEXT("A");
    State.A.bParked = true;
    State.Status = TEXT("reset_required");
    TestTrue(TEXT("Reset is explicit"), DeliveryTask(State, true).NextStep.Contains(TEXT("Enter")));
    State.Status = TEXT("host_offline");
    TestTrue(TEXT("Host outage waits instead of ordering a reset"), DeliveryTask(State, true).NextStep.Contains(TEXT("等待")));
    State.Status = TEXT("both_offline");
    TestTrue(TEXT("Two offline seats suspend the trip"), DeliveryTask(State, true).bLinkLost
        && DeliveryTask(State, true).NextStep.Contains(TEXT("暂停")));
    State.Status = TEXT("host_retry");
    TestTrue(TEXT("Host is reachable again with R, never implicit reset"), DeliveryTask(State, true).NextStep.Contains(TEXT("R"))
        && !DeliveryTask(State, true).NextStep.Contains(TEXT("Enter")));
    State.Status.Reset();
    State.Peer = TEXT("offline");
    TestTrue(TEXT("A lost peer cannot look parked"), DeliveryTask(State, true).Teammate.Contains(TEXT("断线")));
    TestFalse(TEXT("Offline overrides meeting phase"), DeliveryTask(State, true).Teammate.Contains(TEXT("待会车")));
    State.Peer = TEXT("ai");
    TestTrue(TEXT("AI takeover shown"), DeliveryTask(State, true).Teammate.Contains(TEXT("AI")));
    State.Peer.Reset();
    State.Status = TEXT("paused");
    TestFalse(TEXT("Paused does not order entry"), DeliveryTask(State, true).bMustEnterBay);
    State.Status.Reset();
    TestTrue(TEXT("Resumed instruction visible"), DeliveryTask(State, true).bMustEnterBay);
    return true;
}
#endif
