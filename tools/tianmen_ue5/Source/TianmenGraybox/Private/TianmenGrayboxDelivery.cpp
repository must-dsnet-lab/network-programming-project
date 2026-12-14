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
    bool bAccelerated = bCheck && !bInputCheck && !FParse::Param(FCommandLine::Get(), TEXT("TianmenDeliveryRealtime"));
    IConsoleVariable* ShadowBias = nullptr;
    bool bClosePass = false;
    bool bSimulateBlur = false;
    bool bAwaiting = false;
    TArray<float> SharedFrameTimes;
    FString Screenshot;
};

const FTianmenDeliveryFrame* ATianmenGrayboxTruck::GetDeliveryFrame() const
{
    return Delivery && Delivery->State.Seq > 0 ? &Delivery->State : nullptr;
}

bool ATianmenGrayboxTruck::StartDelivery(ATianmenGrayboxTruck* Other, const FTianmenDeliveryOptions& Options)
{
    auto Driver = MakeShared<FTianmenDeliveryDriver>();
    if (!Driver->Link.Open(Options)) { return false; }
    UE_LOG(LogTemp, Display, TEXT("TIANMEN_DELIVERY_SEAT player=%s route=%s difficulty=%s"),
        Options.bPlayerB ? TEXT("B") : TEXT("A"), *Options.Route, *Options.Difficulty);
    // Two full Twin trucks passing at arm's length overflow the non-Nanite marking
    // queue at Epic's -1.5. Only tune the standalone delivery process, respecting overrides.
    if (!GIsEditor)
    {
        IConsoleVariable* Bias = IConsoleManager::Get().FindConsoleVariable(
            TEXT("r.Shadow.Virtual.ResolutionLodBiasDirectional"));
        if (Bias && (Bias->GetFlags() & ECVF_SetByMask) == ECVF_SetByScalability && Bias->GetFloat() == -1.5f)
        {
            Bias->Set(-1.25f, ECVF_SetByScalability);
            Driver->ShadowBias = Bias;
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
    if (GetDeliveryFrame() && Delivery->Action.IsEmpty() && !Delivery->State.bDone && !Delivery->State.InputBlocked())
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
    bParkingBrake = Pose.bParked;
    // The navigation display includes only trucks which have received a road pose.
    bHasRoadSupport = true;
    if (TwinmotionCargo) { TwinmotionCargo->SetVisibility(Pose.bLoaded); }
    // Manual steering is drawn once per local frame below, even if UDP has no new pose.
    if (Delivery && !Delivery->bCheck) { return; }
    Steering = Pose.Steer;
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
    const FString PreviousStatus = Frame.Status;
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
        if (MoveType == ETeleportType::TeleportPhysics)
        {
            UE_LOG(LogTemp, Display, TEXT("TIANMEN_ITINERARY start=%.1f bay=%.1f end=%.1f"),
                Frame.StartM, Frame.BayCenterM, Frame.EndM);
        }
        Driver.LastReply = Now;
        Driver.bAwaiting = false;
        if (Frame.ActionAck == Driver.ActionId) { Driver.Action.Reset(); }
        if (Frame.bShared && (MoveType == ETeleportType::TeleportPhysics || Frame.Status != PreviousStatus))
        {
            UE_LOG(LogTemp, Display, TEXT("TIANMEN_SHARED seat=%s status=%s"), Frame.bPlayerB ? TEXT("B") : TEXT("A"),
                Frame.Status.IsEmpty() ? TEXT("live") : *Frame.Status);
        }
        ApplyDeliveryPose(Frame.Player(), Frame.ElapsedS - Before, MoveType);
        Other->ApplyDeliveryPose(Frame.Teammate(), Frame.ElapsedS - Before, MoveType);
        // Use route separation, not camera distance across adjacent switchbacks.
        // Return to the regular bias after both trucks have cleared the bay.
        const double Separation = FMath::Abs(Frame.A.StationM - Frame.B.StationM);
        const bool bNear = Separation < (Driver.bClosePass ? 65.0 : 55.0);
        if (Driver.ShadowBias && bNear != Driver.bClosePass)
        {
            auto* Bias = Driver.ShadowBias;
            if ((Bias->GetFlags() & ECVF_SetByMask) == ECVF_SetByScalability
                && Bias->GetFloat() == (Driver.bClosePass ? -1.0f : -1.25f))
            {
                Bias->Set(bNear ? -1.0f : -1.25f, ECVF_SetByScalability);
                UE_LOG(LogTemp, Display, TEXT("TIANMEN_DELIVERY_SHADOW directional_bias=%.2f separation=%.1f"),
                    Bias->GetFloat(), Separation);
            }
            Driver.bClosePass = bNear;
        }
        if (Driver.bCheck && !Other->HasRoadSupport())
        {
            UE_LOG(LogTemp, Error, TEXT("TIANMEN_DELIVERY_TEAMMATE_MISSING"));
            FPlatformMisc::RequestExitWithStatus(false, 1);
            return;
        }
        if (Frame.Phase != PreviousPhase || (Frame.bDone && !Driver.FinishedAt))
        {
            if (Frame.bDone)
            {
                UE_LOG(LogTemp, Display, TEXT("TIANMEN_RESULT health=%.1f/%.1f reason=%s fall=%s"),
                    Frame.A.Health, Frame.B.Health, *Frame.Reason, *Frame.FallingTruck);
            }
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

    // Diagnostics only. Measure rendered UE frames, independently of the host simulation clock.
    if (Frame.bShared && Driver.bCheck && Frame.Seq && !Frame.InputBlocked() && !Driver.FinishedAt)
    {
        auto& Times = Driver.SharedFrameTimes;
        if (Times.Num() < 30000) { Times.Add(DeltaSeconds * 1000.0f); }
        if (Frame.bDone)
        {
            Times.Sort();
            const auto* Client = GetWorld()->GetGameViewport();
            const FIntPoint Size = Client && Client->Viewport ? Client->Viewport->GetSizeXY() : FIntPoint::ZeroValue;
            UE_LOG(LogTemp, Display, TEXT("TIANMEN_SHARED_TIMING frames=%d size=%dx%d p50=%.2f p95=%.2f"),
                Times.Num(), Size.X, Size.Y, Times[Times.Num()/2], Times[Times.Num()*95/100]);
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
    if (!bFocused || Frame.InputBlocked()) { CancelKeyboardControls(); }
    ControlKeys.StepSteering(FMath::Min(double(DeltaSeconds), 0.1));
    auto Input = ControlKeys.MakeInput(Player.IsInputKeyDown(EKeys::W), Player.IsInputKeyDown(EKeys::S),
        Player.IsInputKeyDown(EKeys::SpaceBar), bParkingBrake);
    if (Frame.InputBlocked())
    {
        Input.Throttle = Input.Steering = 0.0;
        Input.Braking = true;
    }
    if (!Driver.bCheck && Frame.Seq)
    {
        // The rim, steering dial and front wheels share this frame's keyboard angle.
        // Travel and cargo are still fully authoritative on the host.
        Steering = bFocused && Now - Driver.LastReply <= 0.35 ? Input.Steering : 0.0;
        UpdateTwinmotionWheels(SpeedCmPerSecond * (Frame.ElapsedS - Before),
            TianmenDrive::Curvature(Steering, SpeedCmPerSecond, DriveGeometry()));
    }

    if (Driver.bInputCheck && Frame.Seq)
    {
        if (!Driver.ActionId && Frame.Player().bParked) { SetParkingBrake(); }
        Driver.bSimulateBlur |= Frame.Player().SpeedMps > 0.5;
        bFocused = !Driver.bSimulateBlur;
        Input.Throttle = 1.0;
        Input.ForwardLimitKmh = 14.0;
        if (!bFocused && Frame.Player().bParked && Frame.Player().SpeedMps == 0.0)
        {
            UE_LOG(LogTemp, Display, TEXT("TIANMEN_DELIVERY_INPUT_OK"));
            LeaveDelivery();
            return;
        }
    }

    // Accelerated automation only advances once per reply. Live input never blocks on the socket.
    if (Driver.bAccelerated && Driver.bAwaiting && Now - Driver.LastSend < 0.2) { return; }
    Driver.Link.Send(Input.Throttle, Input.Steering, Input.Braking, int32(Input.ForwardLimitKmh),
        bFocused, Driver.ActionId, Driver.Action, Frame.bDone);
    Driver.bAwaiting = true;
    Driver.LastSend = Now;
}
