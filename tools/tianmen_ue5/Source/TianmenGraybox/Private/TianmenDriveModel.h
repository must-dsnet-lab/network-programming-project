#pragma once

#include "../Public/TianmenGrayboxInput.h"

#include <algorithm>
#include <cmath>

namespace TianmenDrive
{
// The surveyed map keeps its own scale, independent of the truck fitted here.
inline constexpr double RearAxleTurnRadiusCm = 740.0;
inline constexpr double BodyCenterHeightCm = 190.0;
inline constexpr double FixedStepSeconds = 1.0 / 120.0;
inline constexpr double MaximumForwardCmPerSecond = 48.0 / 0.036;
inline constexpr double MaximumReverseCmPerSecond = 125.0;

struct Geometry
{
    double BodyLengthCm;
    double BodyWidthCm;
    double WheelbaseCm;
    double RearAxleToCenterCm;

    constexpr double FrontAxleCm() const { return WheelbaseCm - RearAxleToCenterCm; }
    constexpr double RearAxleCm() const { return -RearAxleToCenterCm; }
};

// Twinmotion source bounds and axle measurements are from the original-scale GLB.
// The reference for the two fixed rear axles is their midpoint.
inline constexpr double TwinModelForwardCm = 17.282915115356445;
inline constexpr double TwinModelRightCm = 2.1970808506011963;
inline constexpr double TwinModelGroundCm = -1.458824146538973;
inline constexpr double TwinRearBogieSourceCm = -218.435;
inline constexpr double TwinSecondAxleAheadOfBogieCm = 311.275;
inline constexpr double TwinAxlesAheadOfBogieCm[] = {483.115, TwinSecondAxleAheadOfBogieCm, 68.715, -68.715};
inline constexpr double TwinWheelHalfTrackCm = 103.13;
inline constexpr double TwinWheelRadiusCm = 55.915;
inline constexpr Geometry TwinTruck{855.7013511657715, 253.940486907959, TwinAxlesAheadOfBogieCm[0],
    -TwinRearBogieSourceCm - TwinModelForwardCm};
inline constexpr const Geometry& GrayboxTruck = TwinTruck;

struct State
{
    double X = 0.0;
    double Y = 0.0;
    double YawRadians = 0.0;
    double SpeedCmPerSecond = 0.0;
    double Steering = 0.0;
};

inline double Approach(double Value, double Target, double MaximumChange)
{
    return Value + std::clamp(Target - Value, -MaximumChange, MaximumChange);
}

inline double Curvature(double Steering, double SpeedCmPerSecond, const Geometry& Truck)
{
    const double Scale = std::max(0.32, 400.0 / std::max(400.0, std::abs(SpeedCmPerSecond)));
    const double WheelAngle = Steering * Scale * std::atan(Truck.WheelbaseCm / RearAxleTurnRadiusCm);
    return std::tan(WheelAngle) / Truck.WheelbaseCm;
}

inline double WheelHeadingRadians(double Curve, double AheadOfBogieCm, double RightOfBogieCm)
{
    // The center of rotation is on the rear bogie's lateral axis.
    return std::atan2(Curve * AheadOfBogieCm, 1.0 - Curve * RightOfBogieCm);
}

inline double WheelDistanceFactor(double Curve, double AheadOfBogieCm, double RightOfBogieCm)
{
    return std::hypot(Curve * AheadOfBogieCm, 1.0 - Curve * RightOfBogieCm);
}

inline State Advance(State Current, Input Controls, double DeltaSeconds, const Geometry& Truck = GrayboxTruck)
{
    Current.Steering = Controls.Steering;
    if (Controls.Parked)
    {
        Current.SpeedCmPerSecond = 0.0;
        return Current;
    }

    const double PreviousSpeed = Current.SpeedCmPerSecond;
    const double ForwardLimit = std::clamp(Controls.ForwardLimitKmh / 0.036, 0.0, MaximumForwardCmPerSecond);
    const double TargetSpeed = Controls.Throttle > 0.0 ? ForwardLimit
        : Controls.Throttle < 0.0 ? -MaximumReverseCmPerSecond : 0.0;
    if (Controls.Braking || PreviousSpeed * TargetSpeed < 0.0)
    {
        // Finish braking before the drivetrain reverses direction on the next step.
        Current.SpeedCmPerSecond = Approach(PreviousSpeed, 0.0, 384.0 * DeltaSeconds);
    }
    else
    {
        const double Rate = TargetSpeed == 0.0 ? 24.0
            : std::abs(PreviousSpeed) > std::abs(TargetSpeed) ? 144.0
            : 155.0 * std::abs(Controls.Throttle);
        Current.SpeedCmPerSecond = Approach(PreviousSpeed, TargetSpeed, Rate * DeltaSeconds);
    }

    const double Distance = (PreviousSpeed + Current.SpeedCmPerSecond) * 0.5 * DeltaSeconds;
    const double OldYaw = Current.YawRadians;
    const double YawChange = Distance * Curvature(Current.Steering, PreviousSpeed, Truck);
    Current.YawRadians += YawChange;

    const double HalfTurn = YawChange * 0.5;
    const double ChordDistance = std::abs(HalfTurn) < 1e-8 ? Distance : Distance * std::sin(HalfTurn) / HalfTurn;
    Current.X += ChordDistance * std::cos(OldYaw + HalfTurn)
        + Truck.RearAxleToCenterCm * (std::cos(Current.YawRadians) - std::cos(OldYaw));
    Current.Y += ChordDistance * std::sin(OldYaw + HalfTurn)
        + Truck.RearAxleToCenterCm * (std::sin(Current.YawRadians) - std::sin(OldYaw));
    return Current;
}
}
