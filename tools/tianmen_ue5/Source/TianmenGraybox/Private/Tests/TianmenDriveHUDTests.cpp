#include "../TianmenDriveHUD.h"

#if WITH_DEV_AUTOMATION_TESTS
#include "Misc/AutomationTest.h"

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FTianmenDriveHUDControlsTest, "Tianmen.HUD.ControlGroups",
    EAutomationTestFlags::EditorContext | EAutomationTestFlags::ClientContext | EAutomationTestFlags::EngineFilter)

bool FTianmenDriveHUDControlsTest::RunTest(const FString& Parameters)
{
    using namespace TianmenDriveHUD;
    const auto Hint = [](const FRows& Rows, const TCHAR* Key) -> FString
    {
        for (const auto& Row : Rows)
        {
            for (const auto& Item : Row.Items)
            {
                if (FCString::Strcmp(Item.Key, Key) == 0) { return Item.Action; }
            }
        }
        return {};
    };
    for (bool bDelivery : {false, true})
    {
        const auto Cab = Controls(SelectMode(true, false, bDelivery), true, false);
        TestTrue(TEXT("Driver's seat always has a clean windshield"), Cab.IsEmpty());
        const auto Map = Controls(SelectMode(false, true, bDelivery), true, false);
        TestEqual(TEXT("Overview uses one slim bar"), Map.Num(), 1);
        TestEqual(TEXT("Overview left drag"), Hint(Map, TEXT("左键")), FString(TEXT("拖动平移")));
        TestEqual(TEXT("Overview right drag"), Hint(Map, TEXT("右键")), FString(TEXT("拖动旋转")));
        TestEqual(TEXT("Wheel only zooms the map"), Hint(Map, TEXT("滚轮")), FString(TEXT("缩放")));
        TestTrue(TEXT("Overview does not advertise steering hold"), Hint(Map, TEXT("A")).IsEmpty());
    }
    const auto Trial = Controls(SelectMode(false, false, false), true, false);
    for (const TCHAR* Key : {TEXT("W"), TEXT("S"), TEXT("A"), TEXT("D"), TEXT("空格"), TEXT("P"),
        TEXT("Shift"), TEXT("F"), TEXT("V"), TEXT("C"), TEXT("R"), TEXT("1"), TEXT("2"), TEXT("3"),
        TEXT("4"), TEXT("5"), TEXT("6"), TEXT("7"), TEXT("8")})
    {
        TestFalse(Key, Hint(Trial, Key).IsEmpty());
    }
    TestEqual(TEXT("Chase right mouse holds steering"), Hint(Trial, TEXT("右键")), FString(TEXT("按住保舵")));
    TestTrue(TEXT("No delivery keys in trial"), Hint(Trial, TEXT("E")).IsEmpty() && Hint(Trial, TEXT("Esc")).IsEmpty());
    const auto Job = SelectMode(false, false, true);
    const auto Waiting = Controls(Job, true, true);
    TestTrue(TEXT("No trial reset until first delivery frame"), Hint(Waiting, TEXT("R")).IsEmpty());
    TestTrue(TEXT("No invented service action before first frame"), Hint(Waiting, TEXT("E")).IsEmpty());
    FTianmenDeliveryFrame Frame;
    const auto Up = Controls(Job, true, true, &Frame);
    TestTrue(TEXT("A unloads"), Hint(Up, TEXT("E")).Contains(TEXT("卸货")));
    TestTrue(TEXT("P releases brake"), Hint(Up, TEXT("P")).Contains(TEXT("松闸")));
    TestTrue(TEXT("Transport has exit and no teleport"), !Hint(Up, TEXT("Esc")).IsEmpty() && Hint(Up, TEXT("6")).IsEmpty());
    Frame.bPlayerB = true;
    TestTrue(TEXT("B loads"), Hint(Controls(Job, true, false, &Frame), TEXT("E")).Contains(TEXT("装货")));
    Frame.B.bServiced = true;
    TestTrue(TEXT("Service is only once"), Hint(Controls(Job, true, true, &Frame), TEXT("E")).IsEmpty());
    const auto English = Controls(Job, false, true, &Frame);
    TestEqual(TEXT("English fallback uses visible key legends"), Hint(English, TEXT("Space")), FString(TEXT("Brake")));
    TestEqual(TEXT("Contact warning translated"), ObstacleLabel(TEXT("Guardrail contact"), true), FString(TEXT("碰到护栏")));
    return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FTianmenDriveHUDFitTest, "Tianmen.HUD.ViewportFit",
    EAutomationTestFlags::EditorContext | EAutomationTestFlags::ClientContext | EAutomationTestFlags::EngineFilter)

bool FTianmenDriveHUDFitTest::RunTest(const FString& Parameters)
{
    using namespace TianmenDriveHUD;
    FTianmenDeliveryFrame Frame;
    for (const bool bChinese : {false, true})
    {
        for (auto Mode : {EMode::Overview, EMode::Trial, EMode::Delivery})
        {
            const bool bMap = Mode == EMode::Overview;
            const auto Rows = Controls(Mode, bChinese, true, &Frame);
            const auto Design = PanelDesign(Rows, bChinese, bMap, true);
            for (const auto& Row : Rows)
            {
                double End = RowStart(bChinese) - 16;
                for (const auto& Item : Row.Items)
                {
                    End += KeyWidth(Item.Key) + 6 + SlotWidth(Item.Action) + 16;
                }
                TestTrue(TEXT("The last label has a full right inset"), End + 16 <= Design.X);
            }
            for (const auto Size : {FVector2D(800, 450), FVector2D(1280, 720), FVector2D(1920, 1080),
                FVector2D(2560, 1600), FVector2D(3440, 1440)})
            {
                const auto Panel = FitPanel(Size, Design, bMap);
                TestTrue(TEXT("Controls stay inside viewport and out of the central route"),
                    Panel.X > 0 && Panel.Y > 0 && Panel.X + Panel.Width < Size.X
                    && Panel.Y + Panel.Height < Size.Y * (bMap ? 0.1 : 0.5));
            }
        }
    }
    return true;
}
#endif
