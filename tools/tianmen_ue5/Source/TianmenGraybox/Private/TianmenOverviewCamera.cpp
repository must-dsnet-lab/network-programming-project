#include "TianmenOverviewCamera.h"

#include "Camera/CameraComponent.h"
#include "Dom/JsonObject.h"
#include "Engine/StaticMeshActor.h"
#include "EngineUtils.h"
#include "Math/RotationMatrix.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
#include "Serialization/JsonSerializer.h"

namespace TianmenOverview
{
namespace
{
constexpr double HorizontalFieldOfView = 52.0;
constexpr double FrameFill = 0.83;
constexpr double OrbitDegreesPerMouseUnit = 0.075;
const FVector2D DefaultViewport(1920.0, 1080.0);

FVector2D UseViewport(const FVector2D& Viewport)
{
    return Viewport.X > 0.0 && Viewport.Y > 0.0 ? Viewport : DefaultViewport;
}

TArray<FVector> LoadFramePoints()
{
    FString Source;
    const FString Path = FPaths::ProjectContentDir() / TEXT("Tianmen/Data/TianmenRoadDisplay.json");
    TSharedPtr<FJsonObject> Object;
    const TArray<TSharedPtr<FJsonValue>>* Rows = nullptr;
    if (!FFileHelper::LoadFileToString(Source, *Path)
        || !FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Source), Object) || !Object.IsValid()
        || !Object->TryGetArrayField(TEXT("overview_points_cm"), Rows) || Rows->Num() < 8)
    {
        return {};
    }
    TArray<FVector> Points;
    Points.Reserve(Rows->Num());
    for (const auto& Row : *Rows)
    {
        const TArray<TSharedPtr<FJsonValue>>* Coordinates = nullptr;
        FVector Point;
        if (!Row->TryGetArray(Coordinates) || Coordinates->Num() != 3
            || !(*Coordinates)[0]->TryGetNumber(Point.X) || !(*Coordinates)[1]->TryGetNumber(Point.Y)
            || !(*Coordinates)[2]->TryGetNumber(Point.Z) || Point.ContainsNaN())
        {
            return {};
        }
        Points.Add(Point);
    }
    return Points;
}
}

void FView::Reset(UWorld* World, const FVector& FallbackFocus)
{
    const FView Defaults;
    if (World != nullptr && BoundsWorld.Get() == World)
    {
        PanOffset = Defaults.PanOffset;
        YawDegrees = Defaults.YawDegrees;
        PitchDownDegrees = Defaults.PitchDownDegrees;
        ZoomScale = Defaults.ZoomScale;
        return;
    }
    FBox Bounds(ForceInit);
    if (World != nullptr)
    {
        for (TActorIterator<AStaticMeshActor> It(World); It; ++It)
        {
            // Road includes the station aprons. Keep distant scenery out of the default fit.
            if (It->ActorHasTag(TEXT("RoadSupport")) || It->ActorHasTag(TEXT("River")))
            {
                Bounds += It->GetComponentsBoundingBox(true);
            }
        }
    }
    const TArray<FVector> Points = Bounds.IsValid ? LoadFramePoints() : TArray<FVector>();
    Reset(Bounds.IsValid ? Bounds : Defaults.MapBounds.ShiftBy(FallbackFocus));
    if (!Points.IsEmpty())
    {
        FBox PointBounds(ForceInit);
        for (const FVector& Point : Points)
        {
            PointBounds += Point;
        }
        // Coordinates describe the same road and river meshes. Ignore stale data from a different map.
        if (PointBounds.Min.Equals(Bounds.Min, 100.0) && PointBounds.Max.Equals(Bounds.Max, 100.0))
        {
            FramePoints = Points;
            UE_LOG(LogTemp, Display, TEXT("TIANMEN_OVERVIEW_POINTS_OK points=%d tagged_size_cm=%s"),
                FramePoints.Num(), *Bounds.GetSize().ToCompactString());
        }
        else
        {
            UE_LOG(LogTemp, Warning, TEXT("Tianmen overview fell back to mesh bounds: min offset %s, max offset %s cm"),
                *(PointBounds.Min - Bounds.Min).ToCompactString(), *(PointBounds.Max - Bounds.Max).ToCompactString());
        }
    }
    else
    {
        UE_LOG(LogTemp, Display, TEXT("Tianmen overview using %s bounds"),
            Bounds.IsValid ? TEXT("tagged mesh") : TEXT("local fallback"));
    }
    BoundsWorld = World;
}

void FView::Reset(const FBox& Bounds, TConstArrayView<FVector> Points)
{
    *this = FView();
    if (Bounds.IsValid)
    {
        MapBounds = Bounds;
    }
    FramePoints.Append(Points.GetData(), Points.Num());
}

FViewPose FView::GetPose(const FVector2D& ViewportSize) const
{
    const FVector2D Viewport = UseViewport(ViewportSize);
    const FRotator Rotation(-PitchDownDegrees, YawDegrees, 0.0);
    const double HorizontalTangent = FMath::Tan(FMath::DegreesToRadians(HorizontalFieldOfView * 0.5));
    const double HorizontalLimit = HorizontalTangent * FrameFill;
    const double VerticalLimit = HorizontalLimit * Viewport.Y / Viewport.X;
    const FVector Center = MapBounds.GetCenter();
    // Fit the complete map in its reset orientation. During rotation, use the
    // same world-space pivot and range so the point being inspected stays put.
    const FRotationMatrix FitAxes{FRotator(-DefaultPitchDownDegrees, DefaultYawDegrees, 0.0)};
    FVector2D Lower(-DBL_MAX, -DBL_MAX);
    FVector2D Upper(DBL_MAX, DBL_MAX);
    double Distance = 0.0;
    const auto Accumulate = [&](const FVector& Point)
    {
        const FVector Local = FitAxes.InverseTransformVector(Point - Center);
        const FVector2D Position(Local.Y, Local.Z);
        const FVector2D Limit(HorizontalLimit * Local.X, VerticalLimit * Local.X);
        Lower = FVector2D(FMath::Max(Lower.X, Position.X - Limit.X), FMath::Max(Lower.Y, Position.Y - Limit.Y));
        Upper = FVector2D(FMath::Min(Upper.X, Position.X + Limit.X), FMath::Min(Upper.Y, Position.Y + Limit.Y));
        Distance = FMath::Max(Distance, 1500.0 - Local.X);
    };
    if (FramePoints.IsEmpty())
    {
        for (double X : {MapBounds.Min.X, MapBounds.Max.X})
        {
            for (double Y : {MapBounds.Min.Y, MapBounds.Max.Y})
            {
                for (double Z : {MapBounds.Min.Z, MapBounds.Max.Z})
                {
                    Accumulate(FVector(X, Y, Z));
                }
            }
        }
    }
    else
    {
        for (const FVector& Point : FramePoints)
        {
            Accumulate(Point);
        }
    }
    // Each sample bounds the sideways camera offsets that can contain it at this depth.
    // Choose the nearest eye with non-empty intervals and center the view within them.
    Distance = FMath::Max3(Distance, (Lower.X - Upper.X) / (2.0 * HorizontalLimit),
        (Lower.Y - Upper.Y) / (2.0 * VerticalLimit));
    const FVector2D Offset = (Lower + Upper) * 0.5;
    const float FieldOfView = FMath::RadiansToDegrees(2.0 * FMath::Atan(HorizontalTangent / ZoomScale));
    const FVector Pivot = Center + FVector(PanOffset, 0.0) + FitAxes.TransformVector(FVector(0.0, Offset.X, Offset.Y));
    return {Pivot - Rotation.Vector() * Distance, Rotation, FieldOfView, Distance};
}

void FView::Pan(double DeltaX, double DeltaY, const FVector2D& ViewportSize)
{
    const FVector2D Viewport = UseViewport(ViewportSize);
    const FViewPose Pose = GetPose(Viewport);
    const double T = FMath::Tan(FMath::DegreesToRadians(Pose.FieldOfView * 0.5));
    const double CmPerPixel = Pose.OrbitDistanceCm * 2.0 * T / Viewport.X;
    const double Slope = FMath::Sin(FMath::DegreesToRadians(PitchDownDegrees));
    const FVector Right = Pose.Rotation.RotateVector(FVector::RightVector);
    const FVector Up = Pose.Rotation.RotateVector(FVector::UpVector);
    PanOffset += FVector2D(-DeltaX * Right + DeltaY * Up / FMath::Square(Slope)) * CmPerPixel;
    const FVector Size = MapBounds.GetSize();
    const double PanLimit = FMath::Max(Size.X, Size.Y);
    if (PanOffset.SizeSquared() > FMath::Square(PanLimit))
    {
        PanOffset = PanOffset.GetSafeNormal() * PanLimit;
    }
}

void FView::Rotate(double DeltaX, double DeltaY)
{
    YawDegrees = FRotator::NormalizeAxis(YawDegrees + DeltaX * OrbitDegreesPerMouseUnit);
    PitchDownDegrees = FMath::Clamp(PitchDownDegrees - DeltaY * OrbitDegreesPerMouseUnit, 18.0, 89.0);
}

void FView::Zoom(double WheelSteps)
{
    ZoomScale = FMath::Clamp(ZoomScale * FMath::Pow(1.18, FMath::Clamp(WheelSteps, -8.0, 8.0)), 0.5, 24.0);
}

void FView::Apply(UCameraComponent& Camera, const FVector2D& ViewportSize) const
{
    const FViewPose Pose = GetPose(ViewportSize);
    Camera.SetAspectRatioAxisConstraint(AspectRatio_MaintainXFOV);
    Camera.bOverrideAspectRatioAxisConstraint = true;
    Camera.SetFieldOfView(Pose.FieldOfView);
    Camera.SetWorldLocationAndRotation(Pose.Location, Pose.Rotation);
}
}
