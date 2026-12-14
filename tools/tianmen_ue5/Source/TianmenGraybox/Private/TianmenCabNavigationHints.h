#pragma once

#include "TianmenCabDisplays.h"

namespace TianmenCabDisplays
{
struct FNavigationHints
{
    int32 RoadDirection = 0;
    TOptional<int32> VehicleM;
    TOptional<int32> BendM;
    TOptional<int32> BayM;
    bool bAssignedBay = false;
};

// Truck positions are chassis centers. Forward is the truck's horizontal heading.
FNavigationHints FindNavigationHints(const FRoute& Route, const FVector& VehicleLocationCm,
    const FVector2D& Forward, TConstArrayView<FVector> OtherTruckLocationsCm, double AssignedBayM = 0.0);
}
