#pragma once

#include <algorithm>
#include <cmath>

namespace TianmenContact
{
inline constexpr double GravityCmPerSecondSquared = 980.0;

inline double PitchOnSingleAxle(double PitchDegrees, bool FrontSupported, bool RearSupported, double DeltaSeconds)
{
    if (FrontSupported == RearSupported)
    {
        return PitchDegrees;
    }
    const double Target = FrontSupported ? 24.0 : -24.0;
    const double MaximumChange = 38.0 * DeltaSeconds;
    return PitchDegrees + std::clamp(Target - PitchDegrees, -MaximumChange, MaximumChange);
}

inline bool IsSupportingContact(bool HasSupportingTag, double NormalZ)
{
    return HasSupportingTag && NormalZ >= 0.38;
}

inline bool ShouldSettleOnSlope(double SpeedCmPerSecond, double TangentialAccelerationCmPerSecondSquared)
{
    return SpeedCmPerSecond < 14.0 && TangentialAccelerationCmPerSecondSquared < 130.0;
}

inline double ImpactStrengthFromSpeed(double NormalSpeedCmPerSecond)
{
    return std::sqrt(std::clamp((NormalSpeedCmPerSecond - 12.0) / 368.0, 0.0, 1.0));
}

inline double TangentialSpeedFraction(double NormalSpeedFraction)
{
    const double Normal = std::clamp(NormalSpeedFraction, 0.0, 1.0);
    return 0.85 * std::sqrt(1.0 - Normal * Normal);
}

inline double ReboundSpeed(double NormalSpeedCmPerSecond)
{
    return std::clamp(NormalSpeedCmPerSecond * 0.22, 0.0, 95.0);
}

inline double VerticalDistance(double VerticalSpeedCmPerSecond, double DeltaSeconds)
{
    return (VerticalSpeedCmPerSecond - 0.5 * GravityCmPerSecondSquared * DeltaSeconds) * DeltaSeconds;
}
}
