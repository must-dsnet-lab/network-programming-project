#include "../TianmenDriveModel.h"

#if defined(TIANMEN_STANDALONE_TEST) || WITH_DEV_AUTOMATION_TESTS

#include <array>
#include <chrono>
#include <iomanip>
#include <sstream>

#if defined(TIANMEN_STANDALONE_TEST)
#include <iostream>
#else
#include "Misc/AutomationTest.h"
#endif

// Isolate the existing free-drive kernel. It has no payload, road or grade input.
// The delivery session consumes the same keyboard steering but runs motion in Python.
namespace TianmenPhysicsBaseline
{
using namespace TianmenDrive;

static State Drive(double StartKmh, Input Controls, int Steps)
{
    State Truck;
    Truck.SpeedCmPerSecond = StartKmh / 0.036;
    for (int Step = 0; Step < Steps; ++Step)
    {
        Truck = Advance(Truck, Controls, FixedStepSeconds);
    }
    return Truck;
}

static double ReturnSeconds(int Hz)
{
    KeyboardControls Keys;
    Keys.SetKey(KeyboardKey::SteerRight, true, 0.0);
    Keys.SetKey(KeyboardKey::SteerRight, false, 2.0);
    if (Keys.GetSteering() != 1.0)
    {
        return -1.0;
    }
    for (int Step = 1; Step <= 3 * Hz; ++Step)
    {
        Keys.StepSteering(1.0 / Hz);
        if (Keys.GetSteering() == 0.0)
        {
            return double(Step) / Hz;
        }
    }
    return -1.0;
}

// One warm-up, nine timed batches. Consume the output to prevent dead-code elimination.
static double MedianStepUs()
{
    using Clock = std::chrono::steady_clock;
    constexpr int Steps = 12000;
    std::array<double, 9> Samples;
    for (int Batch = -1; Batch < int(Samples.size()); ++Batch)
    {
        const auto Start = Clock::now();
        const State End = Drive(14.0, {1.0, 1.0, false, false, 14.0}, Steps);
        volatile double Checksum = End.X + End.Y + End.YawRadians + End.SpeedCmPerSecond;
        const double Us = std::chrono::duration<double, std::micro>(Clock::now() - Start).count();
        if (!std::isfinite(Checksum))
        {
            return -1.0;
        }
        if (Batch >= 0)
        {
            Samples[Batch] = Us / Steps;
        }
    }
    std::sort(Samples.begin(), Samples.end());
    return Samples[Samples.size() / 2];
}

static bool Measure(std::string& Output)
{
    constexpr Input Gas{1.0, 0.0, false, false, 48.0};
    const State Pull = Drive(0.0, Gas, 600);
    const State Coast = Drive(14.0, {0.0, 0.0, false, false}, 360);
    const State Right = Drive(14.0, {0.0, 1.0, false, false}, 360);
    const State Left = Drive(14.0, {0.0, -1.0, false, false}, 360);
    const double RearX = Right.X + TwinTruck.RearAxleToCenterCm * (1.0 - std::cos(Right.YawRadians));
    const double RadiusM = RearX / std::sin(Right.YawRadians) / 100.0;
    State Brake;
    Brake.SpeedCmPerSecond = 14.0 / 0.036;
    int Steps = 0;
    while (Steps < 360 && Brake.SpeedCmPerSecond > 0.0)
    {
        Brake = Advance(Brake, {0.0, 0.0, true, false}, FixedStepSeconds);
        ++Steps;
    }
    const double Release30 = ReturnSeconds(30);
    const double Release60 = ReturnSeconds(60);
    const double Release120 = ReturnSeconds(120);
    const double StepUs = MedianStepUs();

    std::ostringstream Line;
    Line.imbue(std::locale::classic());
    Line << std::setprecision(12) << "TIANMEN_PHYSICS_BASELINE"
        << " step_s=" << FixedStepSeconds
        << " gas_5s_kmh=" << Pull.SpeedCmPerSecond * 0.036 << " gas_5s_m=" << Pull.X / 100.0
        << " coast_3s_kmh=" << Coast.SpeedCmPerSecond * 0.036 << " coast_3s_m=" << Coast.X / 100.0
        << " brake_s=" << Steps * FixedStepSeconds << " brake_m=" << Brake.X / 100.0
        << " turn_radius_m=" << RadiusM << " right_yaw_rad=" << Right.YawRadians
        << " right_x_m=" << Right.X / 100.0 << " right_y_m=" << Right.Y / 100.0
        << " return_30hz_s=" << Release30 << " return_60hz_s=" << Release60
        << " return_120hz_s=" << Release120 << " median_step_us=" << StepUs;
    Output = Line.str();
    return std::abs(FixedStepSeconds * 120 - 1.0) < 1e-9 && Pull.X > Coast.X && Coast.X > Brake.X
        && Brake.X > 0 && Brake.SpeedCmPerSecond == 0 && Right.YawRadians > 0 && Right.Y > 0
        && std::abs(Right.YawRadians + Left.YawRadians) < 1e-9 && std::abs(Right.Y + Left.Y) < 1e-7
        && std::abs(RadiusM * 100.0 - RearAxleTurnRadiusCm) < 1e-7
        && Release30 > 0 && Release60 > 0 && Release120 > 0 && StepUs > 0;
}
}

#if defined(TIANMEN_STANDALONE_TEST)
int main()
{
    std::string Output;
    const bool Passed = TianmenPhysicsBaseline::Measure(Output);
    std::cout << Output << '\n';
    return Passed ? 0 : 1;
}
#else
IMPLEMENT_SIMPLE_AUTOMATION_TEST(FTianmenPhysicsBaselineTest, "Tianmen.Physics.Baseline",
    EAutomationTestFlags::EditorContext | EAutomationTestFlags::ClientContext | EAutomationTestFlags::EngineFilter)

bool FTianmenPhysicsBaselineTest::RunTest(const FString& Parameters)
{
    std::string Output;
    const bool Passed = TianmenPhysicsBaseline::Measure(Output);
    UE_LOG(LogTemp, Display, TEXT("%s"), UTF8_TO_TCHAR(Output.c_str()));
    return TestTrue(TEXT("Free-drive braking, mirrored turn, keyboard return and timing"), Passed);
}
#endif
#endif
