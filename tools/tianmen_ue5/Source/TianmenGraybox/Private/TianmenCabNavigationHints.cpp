#include "TianmenCabNavigationHints.h"

#include "Algo/BinarySearch.h"
#include "TianmenDriveModel.h"

namespace TianmenCabDisplays
{
namespace
{
constexpr double BendLookAheadM = 180.0;
constexpr double TrafficLookAheadM = 300.0;
constexpr double RoadsideReachCm = 800.0;
constexpr double GradeToleranceCm = 250.0;

struct FRoadProjection
{
    double ChainageM;
    FVector2D Tangent;
};

TOptional<FRoadProjection> ProjectTruck(const TArray<FRoadSample>& Samples, const FVector& ChassisCm)
{
    const FVector GroundCm = ChassisCm - FVector(0.0, 0.0, TianmenDrive::BodyCenterHeightCm);
    const FVector2D GroundXY(GroundCm);
    double BestScore = TNumericLimits<double>::Max();
    TOptional<FRoadProjection> Best;
    for (int32 Index = 1; Index < Samples.Num(); ++Index)
    {
        const FRoadSample& A = Samples[Index - 1];
        const FRoadSample& B = Samples[Index];
        const FVector2D Start(A.LocationCm);
        const FVector2D Segment = FVector2D(B.LocationCm) - Start;
        const double ExtentSquared = Segment.SizeSquared();
        if (ExtentSquared <= UE_SMALL_NUMBER) { continue; }

        const FVector2D Offset = GroundXY - Start;
        const double Fraction = FMath::Clamp(FVector2D::DotProduct(Offset, Segment) / ExtentSquared, 0.0, 1.0);
        const double LateralSquared = (Offset - Segment * Fraction).SizeSquared();
        const double GradeDelta = GroundCm.Z - FMath::Lerp(A.LocationCm.Z, B.LocationCm.Z, Fraction);
        if (LateralSquared > FMath::Square(RoadsideReachCm) || FMath::Abs(GradeDelta) > GradeToleranceCm)
        {
            continue;
        }
        // Grade separates stacked road passes even when a truck is stopped off center in a bay.
        const double Score = LateralSquared + 4.0 * FMath::Square(GradeDelta);
        if (Score < BestScore)
        {
            BestScore = Score;
            Best.Emplace(FRoadProjection{FMath::Lerp(A.ChainageM, B.ChainageM, Fraction), Segment.GetSafeNormal()});
        }
    }
    return Best;
}

FVector2D RoadPoint(const TArray<FRoadSample>& Samples, double ChainageM)
{
    const int32 Right = FMath::Clamp(Algo::LowerBoundBy(Samples, ChainageM, &FRoadSample::ChainageM), 1,
        Samples.Num() - 1);
    const FRoadSample& A = Samples[Right - 1];
    const FRoadSample& B = Samples[Right];
    const double Fraction = FMath::Clamp((ChainageM - A.ChainageM) / (B.ChainageM - A.ChainageM), 0.0, 1.0);
    return FVector2D(FMath::Lerp(A.LocationCm, B.LocationCm, Fraction));
}

TOptional<int32> FindBend(const TArray<FRoadSample>& Samples, double EgoM, double Direction)
{
    // Compare successive 14 m road chords so individual sample turns do not trigger a warning.
    constexpr double ChordLengthM = 14.0;
    constexpr double ProbeSpacingM = 1.0;
    const double SharpTurnDot = FMath::Cos(FMath::DegreesToRadians(42.0));
    const double MinimumM = Samples[0].ChainageM + ChordLengthM;
    const double MaximumM = Samples.Last().ChainageM - ChordLengthM;
    for (double DistanceM = 0.0; DistanceM <= BendLookAheadM; DistanceM += ProbeSpacingM)
    {
        const double ProbeM = EgoM + Direction * DistanceM;
        if (ProbeM < MinimumM || ProbeM > MaximumM) { continue; }
        const FVector2D Point = RoadPoint(Samples, ProbeM);
        const FVector2D Before = (Point - RoadPoint(Samples, ProbeM - ChordLengthM)).GetSafeNormal();
        const FVector2D After = (RoadPoint(Samples, ProbeM + ChordLengthM) - Point).GetSafeNormal();
        if (!Before.IsNearlyZero() && !After.IsNearlyZero()
            && FVector2D::DotProduct(Before, After) <= SharpTurnDot)
        {
            return FMath::RoundToInt(DistanceM);
        }
    }
    return {};
}
}

FNavigationHints FindNavigationHints(const FRoute& Route, const FVector& VehicleLocationCm,
    const FVector2D& Forward, TConstArrayView<FVector> OtherTruckLocationsCm, double AssignedBayM)
{
    FNavigationHints Hints;
    const TOptional<FRoadProjection> Ego = ProjectTruck(Route.Samples, VehicleLocationCm);
    if (!Ego.IsSet()) { return Hints; }

    const double Alignment = FVector2D::DotProduct(Ego->Tangent, Forward);
    if (FMath::Abs(Alignment) < 0.25) { return Hints; }
    Hints.RoadDirection = Alignment > 0.0 ? 1 : -1;
    const double Direction = Hints.RoadDirection;

    double NearestTruckM = TrafficLookAheadM;
    for (const FVector& LocationCm : OtherTruckLocationsCm)
    {
        const TOptional<FRoadProjection> Truck = ProjectTruck(Route.Samples, LocationCm);
        if (!Truck.IsSet()) { continue; }
        const double DistanceM = Direction * (Truck->ChainageM - Ego->ChainageM);
        if (DistanceM > 0.0 && DistanceM <= NearestTruckM)
        {
            NearestTruckM = DistanceM;
            Hints.VehicleM = FMath::RoundToInt(DistanceM);
        }
    }

    // Every physical bay is visible. The selected route only changes the nearest bay's label.
    double NearestBayM = TrafficLookAheadM;
    for (const FParkingBay& Bay : Route.Bays)
    {
        const double EntryM = Direction > 0.0 ? Bay.StartM : Bay.EndM;
        const double ExitM = Direction > 0.0 ? Bay.EndM : Bay.StartM;
        if (Direction * (ExitM - Ego->ChainageM) < 0.0) { continue; }
        const double DistanceM = FMath::Max(0.0, Direction * (EntryM - Ego->ChainageM));
        if (DistanceM <= NearestBayM)
        {
            NearestBayM = DistanceM;
            Hints.BayM = FMath::RoundToInt(DistanceM);
            Hints.bAssignedBay = AssignedBayM > 0.0 && AssignedBayM >= Bay.StartM && AssignedBayM <= Bay.EndM;
        }
    }
    Hints.BendM = FindBend(Route.Samples, Ego->ChainageM, Direction);
    return Hints;
}
}
