#if defined(TIANMEN_STANDALONE_TEST)

#include "../TianmenDriveModel.h"
#include "../../Public/TianmenGrayboxInput.h"

#include <cassert>
#include <cmath>

using namespace TianmenDrive;

void TestPrecisionSteering()
{
    KeyboardControls keys;
    keys.SetKey(KeyboardKey::SteerRight, true, 1.00);
    keys.StepSteering(FixedStepSeconds);
    keys.SetKey(KeyboardKey::HoldSteering, true, 1.005);
    keys.SetKey(KeyboardKey::SteerRight, false, 1.005);
    const double tap = keys.GetSteering();
    assert(std::abs(tap - 0.0025) < 1e-9);
    keys.AdvanceClock(2.0);
    for (int step = 0; step < 20; ++step)
    {
        keys.StepSteering(FixedStepSeconds);
    }
    assert(keys.GetSteering() == tap);

    keys.SetKey(KeyboardKey::SteerLeft, true, 2.0);
    keys.SetKey(KeyboardKey::SteerLeft, false, 2.60);
    assert(std::abs(keys.GetSteering() - (tap - 0.30)) < 1e-9);
    keys.SetKey(KeyboardKey::HoldSteering, false, 2.70);
    const double beforeReturn = keys.GetSteering();
    keys.StepSteering(FixedStepSeconds);
    assert(keys.GetSteering() > beforeReturn && keys.GetSteering() < 0.0);
    for (int step = 0; step < 360; ++step)
    {
        keys.StepSteering(FixedStepSeconds);
    }
    assert(keys.GetSteering() == 0.0);

    keys.SetKey(KeyboardKey::SteerRight, true, 6.0);
    keys.SetKey(KeyboardKey::SteerRight, false, 6.50);
    assert(std::abs(keys.GetSteering() - 0.25) < 1e-9);
    keys.StepSteering(FixedStepSeconds);
    assert(keys.GetSteering() < 0.25);

    State lowSpeed;
    lowSpeed.SpeedCmPerSecond = 400.0;
    State highSpeed;
    highSpeed.SpeedCmPerSecond = 1200.0;
    lowSpeed = Advance(lowSpeed, {0.0, 1.0, false, false}, FixedStepSeconds);
    highSpeed = Advance(highSpeed, {0.0, 1.0, false, false}, FixedStepSeconds);
    assert(highSpeed.YawRadians < lowSpeed.YawRadians);
}

void TestSpeedLimitAndReverse()
{
    KeyboardControls keys;
    assert(keys.GetSpeedLimitKmh() == 0);
    assert(keys.MakeInput(true, false, false, false).Throttle == 0.0);
    assert(keys.MakeInput(false, true, false, false).Throttle == 0.0);

    const int limits[] = {6, 14, 24, 36, 48, 48};
    for (int index = 0; index < 6; ++index)
    {
        const double start = 1.0 + index;
        keys.SetKey(KeyboardKey::LeftShift, true, start);
        keys.SetKey(KeyboardKey::LeftShift, false, start + 0.10);
        assert(keys.GetSpeedLimitKmh() == limits[index]);
    }

    keys.SetKey(KeyboardKey::LeftShift, true, 7.0);
    keys.SetKey(KeyboardKey::RightShift, true, 7.20);
    keys.SetKey(KeyboardKey::LeftShift, false, 7.30);
    keys.AdvanceClock(7.49);
    assert(keys.GetSpeedLimitKmh() == 48);
    keys.AdvanceClock(7.50);
    assert(keys.GetSpeedLimitKmh() == 36);
    keys.AdvanceClock(7.79);
    assert(keys.GetSpeedLimitKmh() == 36);
    keys.AdvanceClock(7.80);
    assert(keys.GetSpeedLimitKmh() == 24);
    keys.SetKey(KeyboardKey::RightShift, false, 7.90);
    assert(keys.GetSpeedLimitKmh() == 24);
    assert(keys.MakeInput(true, true, false, false).Braking);
    assert(keys.MakeInput(false, true, false, false).Throttle < 0.0);

    // A release exactly at the hold threshold must not turn into an upshift.
    keys.SetKey(KeyboardKey::LeftShift, true, 9.0);
    keys.SetKey(KeyboardKey::LeftShift, false, 9.5);
    assert(keys.GetSpeedLimitKmh() == 14);
    assert(keys.MakeInput(true, false, false, false).ForwardLimitKmh == 14);

    State narrowBand;
    for (int step = 0; step < 1'200; ++step)
    {
        narrowBand = Advance(narrowBand, {1.0, 0.0, false, false, 6}, FixedStepSeconds);
    }
    assert(std::abs(narrowBand.SpeedCmPerSecond * 0.036 - 6.0) < 1e-9);
    narrowBand.SpeedCmPerSecond = 0.5;
    const Input reverse{-1.0, 0.0, false, false, 6};
    narrowBand = Advance(narrowBand, reverse, FixedStepSeconds);
    assert(narrowBand.SpeedCmPerSecond == 0.0);
    narrowBand = Advance(narrowBand, reverse, FixedStepSeconds);
    assert(narrowBand.SpeedCmPerSecond < 0.0);

    keys.SetKey(KeyboardKey::LeftShift, true, 12.0);
    keys.SetKey(KeyboardKey::HoldSteering, true, 12.10);
    keys.SetKey(KeyboardKey::SteerRight, true, 12.20);
    keys.AdvanceClock(12.30);
    assert(keys.GetSteering() > 0.0);
    const double steeringBeforeFocusLoss = keys.GetSteering();
    keys.CancelHeldControls();
    keys.SetKey(KeyboardKey::LeftShift, false, 12.40);
    keys.AdvanceClock(13.0);
    assert(keys.GetSpeedLimitKmh() == 14 && keys.GetSteering() == steeringBeforeFocusLoss);
    keys.StepSteering(FixedStepSeconds);
    assert(keys.GetSteering() < steeringBeforeFocusLoss);
}

void TestTwinmotionGeometry()
{
    // The public mesh and local art must trace the same path without asset detection.
    static_assert(GrayboxTruck.BodyLengthCm == TwinTruck.BodyLengthCm);
    static_assert(GrayboxTruck.BodyWidthCm == TwinTruck.BodyWidthCm);
    static_assert(GrayboxTruck.WheelbaseCm == TwinTruck.WheelbaseCm);
    static_assert(GrayboxTruck.RearAxleToCenterCm == TwinTruck.RearAxleToCenterCm);
    assert(std::abs(TwinTruck.WheelbaseCm - 483.115) < 1e-9);
    assert(std::abs(TwinTruck.FrontAxleCm() - TwinTruck.RearAxleCm() - TwinTruck.WheelbaseCm) < 1e-9);
    State truck;
    truck.SpeedCmPerSecond = 300.0;
    const State turned = Advance(truck, {0.0, 1.0, false, false}, FixedStepSeconds, TwinTruck);
    const State fallback = Advance(truck, {0.0, 1.0, false, false}, FixedStepSeconds);
    assert(fallback.X == turned.X && fallback.Y == turned.Y && fallback.YawRadians == turned.YawRadians);
    const double rearX = turned.X + TwinTruck.RearAxleCm() * std::cos(turned.YawRadians);
    const double rearY = turned.Y + TwinTruck.RearAxleCm() * std::sin(turned.YawRadians);
    assert(std::abs((rearX - TwinTruck.RearAxleCm()) / std::sin(turned.YawRadians)
        - RearAxleTurnRadiusCm) < 1e-9);
    assert(std::abs(rearY - RearAxleTurnRadiusCm * (1.0 - std::cos(turned.YawRadians))) < 1e-9);

    const double curvature = Curvature(1.0, 300.0, TwinTruck);
    const double right = WheelHeadingRadians(curvature, TwinTruck.WheelbaseCm, TwinWheelHalfTrackCm);
    const double left = WheelHeadingRadians(curvature, TwinTruck.WheelbaseCm, -TwinWheelHalfTrackCm);
    const double second = WheelHeadingRadians(curvature, TwinSecondAxleAheadOfBogieCm, TwinWheelHalfTrackCm);
    assert(right > left && left > second && second > 0.0);
    assert(std::abs(WheelHeadingRadians(-curvature, TwinTruck.WheelbaseCm, -TwinWheelHalfTrackCm) + right) < 1e-9);
    assert(WheelHeadingRadians(Curvature(1.0, 1200.0, TwinTruck), TwinTruck.WheelbaseCm, TwinWheelHalfTrackCm) < right);
    assert(WheelHeadingRadians(0.0, TwinTruck.WheelbaseCm, TwinWheelHalfTrackCm) == 0.0);
    assert(WheelDistanceFactor(curvature, TwinTruck.WheelbaseCm, -TwinWheelHalfTrackCm)
        > WheelDistanceFactor(curvature, TwinTruck.WheelbaseCm, TwinWheelHalfTrackCm));
    assert(WheelDistanceFactor(0.0, TwinTruck.WheelbaseCm, TwinWheelHalfTrackCm) == 1.0);
}

int main()
{
    TestPrecisionSteering();
    TestSpeedLimitAndReverse();
    TestTwinmotionGeometry();

    State vehicle;
    for (int step = 0; step < 1'200; ++step)
    {
        vehicle = Advance(vehicle, {1.0, 0.0, false, false}, FixedStepSeconds);
    }
    assert(std::abs(vehicle.SpeedCmPerSecond - MaximumForwardCmPerSecond) < 1e-8);
    const State forward = vehicle;

    for (int step = 0; step < 2'880; ++step)
    {
        vehicle = Advance(vehicle, {-1.0, 0.0, false, false}, FixedStepSeconds);
    }
    assert(std::abs(vehicle.SpeedCmPerSecond + MaximumReverseCmPerSecond) < 1e-8);
    assert(vehicle.X < forward.X);

    const State parked = Advance(vehicle, {1.0, 1.0, false, true}, FixedStepSeconds);
    assert(parked.SpeedCmPerSecond == 0.0);
    assert(parked.X == vehicle.X && parked.Y == vehicle.Y);

    State rightTurn;
    rightTurn.SpeedCmPerSecond = 300.0;
    rightTurn.Steering = 1.0;
    const State afterTurn = Advance(rightTurn, {0.0, 1.0, false, false}, FixedStepSeconds);
    const double RearAxleToCenterCm = GrayboxTruck.RearAxleToCenterCm;
    const double rearAxleX = afterTurn.X - RearAxleToCenterCm * std::cos(afterTurn.YawRadians);
    const double rearAxleY = afterTurn.Y - RearAxleToCenterCm * std::sin(afterTurn.YawRadians);
    assert(afterTurn.YawRadians > 0.0 && afterTurn.Y > 0.0);
    assert(std::abs((rearAxleX + RearAxleToCenterCm) / std::sin(afterTurn.YawRadians)
        - RearAxleTurnRadiusCm) < 0.001);
    assert(std::abs(rearAxleY - RearAxleTurnRadiusCm * (1.0 - std::cos(afterTurn.YawRadians))) < 0.001);

    return 0;
}

#endif
