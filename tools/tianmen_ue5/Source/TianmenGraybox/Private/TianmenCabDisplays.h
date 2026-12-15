#pragma once

#include "CoreMinimal.h"
#include "TianmenDeliveryFeedback.h"

class UFont;
class UTextureRenderTarget2D;
struct FTianmenDeliveryFrame;

namespace TianmenCabDisplays
{
struct FVehicleView
{
    FVector LocationCm = FVector::ZeroVector;
    double HeadingDegrees = 0.0;
    double SpeedKmh = 0.0;
    int32 SpeedLimitKmh = 0;
    bool bParked = false;
    bool bReverse = false;
    bool bOffRoad = false;
    FString ScenarioLabel;
    UFont* ChineseFont = nullptr;
    double StartM = 0.0;
    double EndM = 0.0;
    double BayCenterM = 0.0;
    bool OnLeg(double M) const { return EndM <= StartM || (M >= StartM && M <= EndM); }
};

struct FTaskAssignmentView
{
    FString NextStep;
    FString Destination;
    FString Cargo;
    FString Teammate;
    bool bIsUnloadStep = false;
    FString TripLabel;
    FString Durability;
    bool bLowHealth = false;
    bool bMustEnterBay = false;
    bool bLinkLost = false;
    int32 SignalStep = 0;
    FString LinkTitle;
    EDriveNotice Notice = EDriveNotice::None;
    bool bMayMerge = false;

    bool ReplacesInstruments() const { return bLinkLost || Notice == EDriveNotice::Leaving; }
    FLinearColor NextStepColor() const;
    FString Heading(bool bChinese) const;
    FLinearColor HeadingColor() const;
};

FString TaskGearLabel(const FVehicleView& Vehicle, bool bChinese);
FTaskAssignmentView DeliveryTask(const FTianmenDeliveryFrame& Frame, bool bChinese);
FTaskAssignmentView ApplyDeliveryFrame(const FTianmenDeliveryFrame& Frame, FVehicleView& Vehicle,
    const FTianmenDeliveryFeedback* Feedback = nullptr);

struct FRoadSample
{
    double ChainageM;
    FVector LocationCm;
};

struct FStation
{
    FString Id;
    FString Name;
    FVector LocationCm;
    double ChainageM = 0.0;
};

struct FParkingBay
{
    double StartM;
    double EndM;
};

struct FRoute
{
    TArray<FRoadSample> Samples;
    TArray<FStation> Stations;
    TArray<FParkingBay> Bays;
};

bool ParseRouteJson(const FString& Source, FRoute& OutRoute);
bool LoadRoute(FRoute& OutRoute);
FVector2D ProjectRelativeCm(const FVector& PointCm, const FVector& VehicleCm, const FVector2D& Forward);
double FindNearestRoadChainageM(const FRoute& Route, const FVector& LocationCm);
bool DrawTask(UObject* WorldContext, UTextureRenderTarget2D* Target, const FVehicleView& Vehicle,
    const FTaskAssignmentView& Assignment = {});
bool DrawNavigation(UObject* WorldContext, UTextureRenderTarget2D* Target, const FVehicleView& Vehicle,
    const FRoute& Route, TConstArrayView<FVector> OtherTruckLocationsCm, const FTaskAssignmentView& Task = {});
}
