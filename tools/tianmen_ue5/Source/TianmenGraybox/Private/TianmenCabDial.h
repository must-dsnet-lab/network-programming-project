#pragma once

#include "Math/Quat.h"
#include "Math/UnrealMathUtility.h"
#include "Math/Vector.h"

namespace TianmenCabDial
{
inline constexpr int32 MaximumKmh = 48;

inline FQuat Orientation(double Fraction)
{
    // Local +X faces the driver. Increasing the value moves the upright
    // pointer toward the driver's right across the upper half of the face.
    const double Degrees = FMath::Lerp(-128.0, 128.0, FMath::Clamp(Fraction, 0.0, 1.0));
    return FQuat(FVector::ForwardVector, FMath::DegreesToRadians(Degrees));
}
}
