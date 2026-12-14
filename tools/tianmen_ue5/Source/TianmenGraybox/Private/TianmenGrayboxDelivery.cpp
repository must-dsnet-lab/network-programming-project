#include "TianmenGrayboxTruck.h"

#include "Components/StaticMeshComponent.h"
#include "Engine/GameViewportClient.h"
#include "Engine/LocalPlayer.h"
#include "GameFramework/PlayerController.h"
#include "HAL/IConsoleManager.h"
#include "Misc/CommandLine.h"
#include "TianmenDeliveryLink.h"
#include "TianmenDriveModel.h"
#include "UnrealClient.h"

struct FTianmenDeliveryDriver
{
    FTianmenDeliveryLink Link;
    FTianmenDeliveryFrame State;
    TWeakObjectPtr<ATianmenGrayboxTruck> Other;
    double LastReply = FPlatformTime::Seconds();
    double LastSend = -1.0;
    double FinishedAt = 0.0;
    int32 ActionId = 0;
    FString Action;
    bool bCheck = FParse::Param(FCommandLine::Get(), TEXT("TianmenDeliveryCheck"));
    bool bInputCheck = bCheck && FParse::Param(FCommandLine::Get(), TEXT("TianmenDeliveryInputCheck"));
    bool bSimulateBlur = false;
    bool bAwaiting = false;
    FString Screenshot;
};

const FTianmenDeliveryFrame* ATianmenGrayboxTruck::GetDeliveryFrame() const
{
    return Delivery && Delivery->State.Seq > 0 ? &Delivery->State : nullptr;
}

bool ATianmenGrayboxTruck::StartDelivery(ATianmenGrayboxTruck* Other)
{
    auto Driver = MakeShared<FTianmenDeliveryDriver>();
    if (!Driver->Link.Open()) { return false; }
    // Two full Twin trucks passing at arm's length overflow the non-Nanite marking
    // queue at Epic's -1.5. Only tune the standalone delivery process, respecting overrides.
    if (!GIsEditor)
    {
        IConsoleVariable* Bias = IConsoleManager::Get().FindConsoleVariable(
            TEXT("r.Shadow.Virtual.ResolutionLodBiasDirectional"));
        if (Bias && (Bias->GetFlags() & ECVF_SetByMask) == ECVF_SetByScalability && Bias->GetFloat() == -1.5f)
        {
            Bias->Set(-1.25f, ECVF_SetByScalability);
            UE_LOG(LogTemp, Display, TEXT("TIANMEN_DELIVERY_SHADOW directional_bias=%.2f"), Bias->GetFloat());
        }
    }
    Driver->Other = Other;
    if (Driver->bCheck)
    {
        FParse::Value(FCommandLine::Get(), TEXT("TianmenDeliveryScreenshot="), Driver->Screenshot);
    }
    Delivery = Driver;
    bParkingBrake = Other->bParkingBrake = true;
    bCabView = true;
    if (!Driver->Screenshot.IsEmpty())
    {
        CabLookYawDegrees = 13.0;
        CabLookPitchDegrees = -20.0;
    }
    RefreshView();
    return true;
}

void ATianmenGrayboxTruck::QueueDeliveryAction(const TCHAR* Action)
{
    if (GetDeliveryFrame() && Delivery->Action.IsEmpty() && !Delivery->State.bDone)
    {
        ++Delivery->ActionId;
        Delivery->Action = Action;
    }
}

void ATianmenGrayboxTruck::ServiceDelivery()
{
    QueueDeliveryAction(TEXT("service"));
}

void ATianmenGrayboxTruck::LeaveDelivery()
{
    FPlatformMisc::RequestExitWithStatus(false, 0);
}

void ATianmenGrayboxTruck::ApplyDeliveryPose(const FTianmenDeliveryPose& Pose, double Seconds, ETeleportType MoveType)
{
    // The host supplies road-surface coordinates and is the sole motion authority.
    SetActorLocationAndRotation(Pose.RoadCm + FVector::UpVector * TianmenDrive::BodyCenterHeightCm,
        FRotator(Pose.Pitch, Pose.Yaw, 0.0), false, nullptr, MoveType);
    SpeedCmPerSecond = Pose.SpeedMps * (Pose.bReversing ? -100.0 : 100.0);
    Steering = Pose.Steer;
    bParkingBrake = Pose.bParked;
    // The navigation display includes only trucks which have received a road pose.
    bHasRoadSupport = true;
    if (TwinmotionCargo) { TwinmotionCargo->SetVisibility(Pose.bLoaded); }
    if (TwinmotionVisual)
    {
        UpdateTwinmotionWheels(SpeedCmPerSecond * Seconds,
            TianmenDrive::Curvature(Steering, SpeedCmPerSecond, DriveGeometry()));
    }
}

void ATianmenGrayboxTruck::TickDelivery(float DeltaSeconds, const APlayerController& Player)
{
    auto& Driver = *Delivery;
    auto& Frame = Driver.State;
    const double Now = FPlatformTime::Seconds();
    const double Before = Frame.ElapsedS;
    const FString PreviousPhase = Frame.Phase;
    ATianmenGrayboxTruck* Other = Driver.Other.Get();
    if (!Other || Now - Driver.LastReply > 5.0)
    {
        UE_LOG(LogTemp, Error, TEXT("TIANMEN_DELIVERY_INTERRUPTED"));
        FPlatformMisc::RequestExitWithStatus(false, 1);
        return;
    }
    // Teleport only on initial placement. Continuous motion must retain the previous
    // transform so the cab's velocity cancels the driver's camera motion.
    const auto MoveType = Frame.Seq == 0 ? ETeleportType::TeleportPhysics : ETeleportType::None;
    if (Driver.Link.Receive(Frame))
    {
        Driver.LastReply = Now;
        Driver.bAwaiting = false;
        if (Frame.ActionAck == Driver.ActionId) { Driver.Action.Reset(); }
        ApplyDeliveryPose(Frame.A, Frame.ElapsedS - Before, MoveType);
        Other->ApplyDeliveryPose(Frame.B, Frame.ElapsedS - Before, MoveType);
        if (Driver.bCheck && !Other->HasRoadSupport())
        {
            UE_LOG(LogTemp, Error, TEXT("TIANMEN_DELIVERY_TEAMMATE_MISSING"));
            FPlatformMisc::RequestExitWithStatus(false, 1);
            return;
        }
        if (Frame.Phase != PreviousPhase || (Frame.bDone && !Driver.FinishedAt))
        {
            UE_LOG(LogTemp, Display, TEXT("TIANMEN_DELIVERY phase=%s elapsed=%.2f A=%.1f B=%.1f loaded=%d/%d done=%d success=%d"),
                *Frame.Phase, Frame.ElapsedS, Frame.A.StationM, Frame.B.StationM,
                int(Frame.A.bLoaded), int(Frame.B.bLoaded), int(Frame.bDone), int(Frame.bSuccess));
        }
        if (!Driver.Screenshot.IsEmpty() && Frame.ElapsedS > 30.0)
        {
            FScreenshotRequest::RequestScreenshot(Driver.Screenshot, false, false);
            Driver.Screenshot.Reset();
        }
    }

    // Keep acknowledging the terminal state briefly so a dropped datagram cannot duplicate settlement.
    if (Frame.bDone)
    {
        if (!Driver.FinishedAt) { Driver.FinishedAt = Now; }
        if (Now - Driver.FinishedAt > 0.2) { LeaveDelivery(); return; }
    }

    const auto* Local = Player.GetLocalPlayer();
    FViewport* Viewport = Local && Local->ViewportClient ? Local->ViewportClient->Viewport : nullptr;
    bool bFocused = Driver.bCheck || (Viewport && Viewport->IsForegroundWindow());
    if (!bFocused) { CancelKeyboardControls(); }
    ControlKeys.StepSteering(FMath::Min(double(DeltaSeconds), 0.1));
    auto Input = ControlKeys.MakeInput(Player.IsInputKeyDown(EKeys::W), Player.IsInputKeyDown(EKeys::S),
        Player.IsInputKeyDown(EKeys::SpaceBar), bParkingBrake);

    if (Driver.bInputCheck && Frame.Seq)
    {
        if (!Driver.ActionId && Frame.A.bParked) { SetParkingBrake(); }
        Driver.bSimulateBlur |= Frame.A.SpeedMps > 0.5;
        bFocused = !Driver.bSimulateBlur;
        Input.Throttle = 1.0;
        Input.ForwardLimitKmh = 14.0;
        if (!bFocused && Frame.A.bParked && Frame.A.SpeedMps == 0.0)
        {
            UE_LOG(LogTemp, Display, TEXT("TIANMEN_DELIVERY_INPUT_OK"));
            LeaveDelivery();
            return;
        }
    }

    // Accelerated automation only advances once per reply. Live input never blocks on the socket.
    const double Interval = Driver.bCheck && Driver.bAwaiting ? 0.2 : (Driver.bCheck ? 0.0 : 0.010);
    if (Now - Driver.LastSend < Interval) { return; }
    Driver.Link.Send(Input.Throttle, Input.Steering, Input.Braking, int32(Input.ForwardLimitKmh),
        bFocused, Driver.ActionId, Driver.Action, Frame.bDone);
    Driver.bAwaiting = true;
    Driver.LastSend = Now;
}
