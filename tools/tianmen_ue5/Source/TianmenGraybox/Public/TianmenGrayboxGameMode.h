#pragma once

#include "CoreMinimal.h"
#include "GameFramework/GameModeBase.h"
#include "TianmenGrayboxGameMode.generated.h"

class ATargetPoint;
class ATianmenGrayboxTruck;

UCLASS()
class TIANMENGRAYBOX_API ATianmenGrayboxGameMode : public AGameModeBase
{
    GENERATED_BODY()

public:
    ATianmenGrayboxGameMode();

    void OpenScenario(ATianmenGrayboxTruck* PlayerTruck, FName NewScenario);
    FName GetScenario() const { return ActiveScenario; }

protected:
    virtual void StartPlay() override;
    virtual AActor* ChoosePlayerStart_Implementation(AController* Player) override;
    virtual APawn* SpawnDefaultPawnAtTransform_Implementation(AController* NewPlayer,
        const FTransform& SpawnTransform) override;

private:
    void InitializeScene();
    ATargetPoint* FindMarker(FName Tag) const;
    bool ParkOtherTruck();
    bool RunSmokeTest(ATianmenGrayboxTruck* PlayerTruck);
    bool CheckFullThrottle(ATianmenGrayboxTruck* PlayerTruck);
    bool SweepPastParkedTruck(ATianmenGrayboxTruck* PlayerTruck);
    bool SweepHairpin(ATianmenGrayboxTruck* PlayerTruck);
    bool SweepRoadPath(ATianmenGrayboxTruck* PlayerTruck, TConstArrayView<const ATargetPoint*> Stations,
        const TCHAR* PathName);
    bool CheckEdgeHandling(ATianmenGrayboxTruck* PlayerTruck);
    bool CheckTerrainLanding(ATianmenGrayboxTruck* PlayerTruck);
    bool CheckCabView(ATianmenGrayboxTruck* PlayerTruck);
    bool CheckCameraControls(ATianmenGrayboxTruck* PlayerTruck);

    FName ActiveScenario = TEXT("Start");

    UPROPERTY()
    TObjectPtr<ATianmenGrayboxTruck> ParkedTruck;
};
