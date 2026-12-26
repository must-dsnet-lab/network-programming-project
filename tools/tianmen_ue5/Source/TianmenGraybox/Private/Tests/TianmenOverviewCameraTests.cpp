#include "TianmenOverviewCamera.h"

#if WITH_DEV_AUTOMATION_TESTS
#include "Misc/AutomationTest.h"

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FTianmenOverviewCameraTest, "Tianmen.Overview.Framing",
    EAutomationTestFlags::EditorContext | EAutomationTestFlags::ClientContext | EAutomationTestFlags::EngineFilter)

bool FTianmenOverviewCameraTest::RunTest(const FString& Parameters)
{
    const FBox Map(FVector(-44000, -100, -23500), FVector(28100, 109500, 61500));
    const FVector2D Desktop(1920, 1080);
    TianmenOverview::FView View;
    View.Reset(Map);
    const auto FitsMap = [&](const FVector2D& Viewport)
    {
        const TianmenOverview::FViewPose Pose = View.GetPose(Viewport);
        const double H = FMath::Tan(FMath::DegreesToRadians(Pose.FieldOfView * 0.5));
        const double V = H * Viewport.Y / Viewport.X;
        for (double X : {Map.Min.X, Map.Max.X})
        {
            for (double Y : {Map.Min.Y, Map.Max.Y})
            {
                for (double Z : {Map.Min.Z, Map.Max.Z})
                {
                    const FVector Delta = Pose.Rotation.UnrotateVector(FVector(X, Y, Z) - Pose.Location);
                    if (Delta.X <= 0 || FMath::Abs(Delta.Y) > H * Delta.X || FMath::Abs(Delta.Z) > V * Delta.X)
                    {
                        return false;
                    }
                }
            }
        }
        return true;
    };
    const auto Initial = View.GetPose(Desktop);
    TestTrue(TEXT("The route bounds fit at desktop aspect ratio"), FitsMap(Desktop));
    TestTrue(TEXT("The route bounds fit a resized portrait window"), FitsMap(FVector2D(480, 960)));
    View.Rotate(400.0, 450.0);
    const auto Turned = View.GetPose(Desktop);
    const FVector TurnDelta = Turned.Rotation.Vector() - Initial.Rotation.Vector();
    const double Radius = FVector::DotProduct(Initial.Location - Turned.Location, TurnDelta) / TurnDelta.SizeSquared();
    const FVector Pivot = Initial.Location + Radius * Initial.Rotation.Vector();
    TestTrue(TEXT("Dragging around the map leaves its orbit distance and pivot fixed"),
        Radius > 0.0 && Pivot.Equals(Turned.Location + Radius * Turned.Rotation.Vector(), 0.1));
    View.Rotate(-550.0, 2000.0);
    const auto Low = View.GetPose(Desktop);
    TestEqual(TEXT("The shallowest allowed angle is 18 degrees down"), Low.Rotation.Pitch, -18.0);
    TestTrue(TEXT("Further rotation leaves the same map point at screen centre"),
        Pivot.Equals(Low.Location + Radius * Low.Rotation.Vector(), 0.1));
    View.Rotate(0.0, -2000.0);
    const auto Steep = View.GetPose(Desktop);
    TestEqual(TEXT("The steepest allowed angle is 89 degrees down"), Steep.Rotation.Pitch, -89.0);
    View.Zoom(3.0);
    TestTrue(TEXT("Wheel up narrows the field of view"), View.GetPose(Desktop).FieldOfView < Steep.FieldOfView);
    View.Pan(100.0, -80.0, Desktop);
    const auto Moved = View.GetPose(Desktop);
    TestTrue(TEXT("Panning translates the eye in XY without moving its height or orientation"),
        !Moved.Location.Equals(Steep.Location) && FMath::IsNearlyEqual(Moved.Location.Z, Steep.Location.Z)
        && Moved.Rotation.Equals(Steep.Rotation));
    View.Reset(Map);
    const auto Reset = View.GetPose(Desktop);
    TestTrue(TEXT("Reset restores all initial framing"), Reset.Location.Equals(Initial.Location)
        && Reset.Rotation.Equals(Initial.Rotation) && Reset.FieldOfView == Initial.FieldOfView);
    const auto HorizontalPanPixels = [&]()
    {
        const auto Before = View.GetPose(Desktop);
        View.Pan(120.0, 0.0, Desktop);
        const auto After = View.GetPose(Desktop);
        const double FocalPixels = Desktop.X * 0.5 / FMath::Tan(FMath::DegreesToRadians(Before.FieldOfView * 0.5));
        return Before.Rotation.UnrotateVector(Before.Location - After.Location).Y * FocalPixels / Radius;
    };
    TestTrue(TEXT("A wide-shot left drag translates the view by the mouse travel"),
        FMath::IsNearlyEqual(HorizontalPanPixels(), 120.0, 0.1));
    View.Reset(Map);
    View.Zoom(5.0);
    TestTrue(TEXT("A zoomed-in left drag has the same screen speed"),
        FMath::IsNearlyEqual(HorizontalPanPixels(), 120.0, 0.1));

    const TArray<FVector> GroundPoints{
        FVector(-44000, 14000, 400), FVector(-6600, -100, -23500), FVector(28100, 31000, 200),
        FVector(-10000, 63000, 18000), FVector(9500, 82000, 39000), FVector(-7000, 109500, 61500)
    };
    View.Reset(Map, GroundPoints);
    const auto Precise = View.GetPose(Desktop);
    const FVector Forward = Precise.Rotation.Vector();
    TestTrue(TEXT("Rendering the actual points frames more tightly than the conservative bounding box"),
        FVector::DotProduct(Map.GetCenter() - Precise.Location, Forward)
        < FVector::DotProduct(Map.GetCenter() - Initial.Location, Forward) * 0.9);
    const double T = FMath::Tan(FMath::DegreesToRadians(Precise.FieldOfView * 0.5));
    for (const FVector& Point : GroundPoints)
    {
        const FVector Delta = Precise.Rotation.UnrotateVector(Point - Precise.Location);
        TestTrue(TEXT("The tighter fit still shows every scene support point"),
            Delta.X > 0 && FMath::Abs(Delta.Y) <= T * Delta.X
            && FMath::Abs(Delta.Z) <= T * Delta.X * Desktop.Y / Desktop.X);
    }
    return true;
}
#endif
