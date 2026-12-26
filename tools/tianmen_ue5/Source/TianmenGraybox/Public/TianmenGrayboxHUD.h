#pragma once

#include "CoreMinimal.h"
#include "GameFramework/HUD.h"
#include "TianmenGrayboxHUD.generated.h"

UCLASS()
class TIANMENGRAYBOX_API ATianmenGrayboxHUD : public AHUD
{
    GENERATED_BODY()

public:
    virtual void DrawHUD() override;
};
