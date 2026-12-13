#pragma once

#include "CoreMinimal.h"

class ATianmenGrayboxGameMode;
class ATianmenGrayboxTruck;

bool TryStartTianmenRenderProbe(ATianmenGrayboxGameMode& Mode, ATianmenGrayboxTruck* Truck,
    TFunctionRef<void(FName)> AimView);
