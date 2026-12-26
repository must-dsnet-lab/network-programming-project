#pragma once

#include "CoreMinimal.h"
#include "SocketSubsystem.h"

struct FTianmenDeliveryOptions
{
    bool bPlayerB = false;
    FString Route = TEXT("short");
    FString Difficulty = TEXT("normal");
    bool bShared = false;

    bool IsValid() const;
    FName OriginMarker() const;
    static FTianmenDeliveryOptions FromCommandLine();
};

struct FTianmenDeliveryPose
{
    FVector RoadCm = FVector::ZeroVector;
    double Yaw = 0.0;
    double Pitch = 0.0;
    double Roll = 0.0;
    double StationM = 0.0;
    double SpeedMps = 0.0;
    double Steer = 0.0;
    double Health = 100.0;
    int32 Collisions = 0;
    bool bReversing = false;
    bool bParked = true;
    bool bLoaded = false;
    bool bServiced = false;
    bool bInZone = false;
    bool bOffRoad = false;

    bool UsesBaseAnchor() const { return bOffRoad || Roll != 0.0; }
    FTransform ChassisTransform() const;
};

struct FTianmenDeliveryFrame : FTianmenDeliveryOptions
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
    double StartM = 0.0;
    double EndM = 0.0;
    double BayCenterM = 0.0;
    FString Reason;
    FString FallingTruck;
    FString Status;
    FString Peer;
    bool InputBlocked() const { return bShared && !Status.IsEmpty() && Status != TEXT("ready"); }
    bool CanRetry() const { return bShared && (Status == TEXT("reconnecting") || Status == TEXT("host_retry")); }
    bool LinkLost() const
    {
        return !bDone && InputBlocked() && Status != TEXT("waiting") && Status != TEXT("paused");
    }

    const FTianmenDeliveryPose& Player() const { return bPlayerB ? B : A; }
    const FTianmenDeliveryPose& Teammate() const { return bPlayerB ? A : B; }
};

// One ephemeral loopback socket per delivery. Only the game thread uses it.
class FTianmenDeliveryLink
{
public:
    bool Open(const FTianmenDeliveryOptions& Options);
    bool Open(int32 Port, const FString& SessionToken, const FTianmenDeliveryOptions& Options = {});
    void Send(double Throttle, double Steer, bool bBrake, int32 Limit, bool bFocused,
        int32 ActionId, const FString& Action, bool bFinishedAck, bool bMenu = false);
    // Non-blocking. Leaves Out untouched if there is no newer valid state.
    bool Receive(FTianmenDeliveryFrame& Out);

private:
    FUniqueSocket Socket;
    TSharedPtr<FInternetAddr> Endpoint;
    TSharedPtr<FInternetAddr> Sender;
    FString Token;
    FTianmenDeliveryOptions Trip;
    int32 LastSent = 0;
    int32 LastReceived = 0;
    int32 LastAction = 0;
};
