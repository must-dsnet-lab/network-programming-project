#include "../TianmenMirrorVisibility.h"

#if WITH_DEV_AUTOMATION_TESTS
#include "Misc/AutomationTest.h"

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FTianmenMirrorVisibilityTest, "Tianmen.CabScreens.MirrorVisibility",
    EAutomationTestFlags::EditorContext | EAutomationTestFlags::ClientContext | EAutomationTestFlags::EngineFilter)

bool FTianmenMirrorVisibilityTest::RunTest(const FString& Parameters)
{
    const TArray<FVector> Lens = {FVector(100, -130, 10), FVector(100, -110, 10), FVector(100, -115, -10)};
    const auto Visible = [&](double Shift, double Scale)
    {
        return TianmenMirrors::MayBeVisible(Lens, FTransform(FVector(0, Shift, 0)), Scale, 1.6);
    };
    TestFalse(TEXT("All corners outside left"), Visible(0, 1));
    TestTrue(TEXT("Prewarm before the leading edge"), Visible(5, 1));
    TestTrue(TEXT("Visible corner survives even with center out of view"), Visible(11, 1));
    TestTrue(TEXT("Wider projection shows the lens"), Visible(0, 0.75));
    TestFalse(TEXT("All corners outside right"), Visible(250, 1));
    TestTrue(TEXT("Unknown projection keeps the image alive"), Visible(250, 0));
    return true;
}
#endif
