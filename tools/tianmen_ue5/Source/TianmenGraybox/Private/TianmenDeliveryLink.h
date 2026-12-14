#pragma once

#include "CoreMinimal.h"
#include "SocketSubsystem.h"

struct FTianmenDeliveryPose
{
    FVector RoadCm = FVector::ZeroVector;
    double Yaw = 0.0;
    double Pitch = 0.0;
    double StationM = 0.0;
    double SpeedMps = 0.0;
    double Steer = 0.0;
    double Health = 100.0;
    bool bReversing = false;
    bool bParked = true;
    bool bLoaded = false;
    bool bServiced = false;
    bool bInZone = false;
};

struct FTianmenDeliveryFrame
{
    int32 Seq = 0;
    int32 ActionAck = 0;
    double ElapsedS = 0.0;
    FString Phase;
    FString YieldingTruck;
    bool bDone = false;
    bool bSuccess = false;
    FTianmenDeliveryPose A;
    FTianmenDeliveryPose B;
    bool bPlayerB = false;

    const FTianmenDeliveryPose& Player() const { return bPlayerB ? B : A; }
    const FTianmenDeliveryPose& Teammate() const { return bPlayerB ? A : B; }
};

// One ephemeral loopback socket per delivery. Only the game thread uses it.
class FTianmenDeliveryLink
{
public:
    bool Open(bool bDownhill = false);
    bool Open(int32 Port, const FString& SessionToken, bool bDownhill = false);
    void Send(double Throttle, double Steer, bool bBrake, int32 Limit, bool bFocused,
        int32 ActionId, const FString& Action, bool bFinishedAck);
    // Non-blocking. Leaves Out untouched if there is no newer valid state.
    bool Receive(FTianmenDeliveryFrame& Out);

private:
    FUniqueSocket Socket;
    TSharedPtr<FInternetAddr> Endpoint;
    TSharedPtr<FInternetAddr> Sender;
    FString Token;
    bool bPlayerB = false;
    int32 LastSent = 0;
    int32 LastReceived = 0;
    int32 LastAction = 0;
};
