#pragma once

#include "CoreMinimal.h"

class UCameraComponent;
class UWorld;

namespace TianmenOverview
{
struct FViewPose
{
    FVector Location;
    FRotator Rotation;
    float FieldOfView;
    double OrbitDistanceCm;
};

class FView
{
public:
    void Reset(UWorld* World, const FVector& FallbackFocus);
    void Reset(const FBox& Bounds, TConstArrayView<FVector> Points = {});
    void Pan(double DeltaX, double DeltaY, const FVector2D& ViewportSize);
    void Rotate(double DeltaX, double DeltaY);
    void Zoom(double WheelSteps);
    void Apply(UCameraComponent& Camera, const FVector2D& ViewportSize) const;

    FViewPose GetPose(const FVector2D& ViewportSize) const;
    const FBox& GetMapBounds() const { return MapBounds; }

private:
    static constexpr double DefaultYawDegrees = -110.0;
    static constexpr double DefaultPitchDownDegrees = 66.0;
    FBox MapBounds = FBox(FVector(-12000, -12000, -2500), FVector(12000, 12000, 2500));
    TArray<FVector> FramePoints;
    TWeakObjectPtr<UWorld> BoundsWorld;
    FVector2D PanOffset = FVector2D::ZeroVector;
    double YawDegrees = DefaultYawDegrees;
    double PitchDownDegrees = DefaultPitchDownDegrees;
    double ZoomScale = 1.0;
};
}
