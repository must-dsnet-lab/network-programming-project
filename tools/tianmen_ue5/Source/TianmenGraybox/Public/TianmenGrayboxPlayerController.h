#pragma once

#include "CoreMinimal.h"
#include "GameFramework/PlayerController.h"
#include "TianmenGrayboxPlayerController.generated.h"

UCLASS()
class TIANMENGRAYBOX_API ATianmenGrayboxPlayerController : public APlayerController
{
    GENERATED_BODY()

public:
    virtual bool InputKey(const FInputKeyEventArgs& Params) override;
    virtual void PostProcessInput(float DeltaTime, bool bGamePaused) override;
    virtual void FlushPressedKeys() override;
};
