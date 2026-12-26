#pragma once
#include "CoreMinimal.h"

class UCameraComponent;
class UStaticMeshComponent;

// Stand-alone menu scene. No controls or delivery connection are created here.
void StartTianmenMenuScene(UCameraComponent& Camera, UStaticMeshComponent* Cargo, const FString& Channel);
