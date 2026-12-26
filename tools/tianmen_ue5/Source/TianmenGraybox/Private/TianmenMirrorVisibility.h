#pragma once

#include "CoreMinimal.h"

namespace TianmenMirrors
{
// Reject only if the whole reflective polygon is outside the same plane.
// Leave a margin so the capture warms up before a head turn brings it on screen.
inline bool MayBeVisible(TConstArrayView<FVector> Lens, const FTransform& LensToEye,
    double HorizontalScale, double VerticalScale)
{
    if (Lens.IsEmpty() || HorizontalScale <= 0.0 || VerticalScale <= 0.0) { return true; }
    constexpr double Margin = 1.08;
    uint8 Outside = 0x0f;
    for (const FVector& Vertex : Lens)
    {
        const FVector V = LensToEye.TransformPosition(Vertex);
        const double Edge = V.X * Margin;
        const double U = V.Y * HorizontalScale;
        const double W = V.Z * VerticalScale;
        const uint8 Clip = (U < -Edge ? 1 : 0) | (U > Edge ? 2 : 0)
            | (W < -Edge ? 4 : 0) | (W > Edge ? 8 : 0);
        Outside &= Clip;
        if (!Outside) { return true; }
    }
    return false;
}
}
