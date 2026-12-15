#include "TianmenGrayboxTruck.h"

#include "Camera/PlayerCameraManager.h"
#include "Components/AudioComponent.h"
#include "Components/StaticMeshComponent.h"
#include "InputKeyEventArgs.h"
#include "Engine/GameViewportClient.h"
#include "Engine/LocalPlayer.h"
#include "GameFramework/PlayerController.h"
#include "HAL/IConsoleManager.h"
#include "Kismet/GameplayStatics.h"
#include "Misc/App.h"
#include "Misc/CommandLine.h"
#include "Sound/SoundWaveProcedural.h"
#include "TianmenDeliveryFeedback.h"
#include "TianmenDeliveryLink.h"
#include "TianmenDriveModel.h"
#include "UnrealClient.h"

namespace
{
void PlayLinkAlert(UObject* Context)
{
    if (!FApp::CanEverRenderAudio()) { return; }
    // A short, tapered downward chirp. The mixer owns the sound until StopDelayed.
    constexpr int32 Rate = 24000;
    constexpr int32 Count = Rate / 5;
    TArray<int16> Samples;
    Samples.SetNumUninitialized(Count);
    for (int32 I = 0; I < Count; ++I)
    {
        const double T = double(I) / Rate;
        const double Envelope = FMath::Min3(1.0, T / 0.008, (0.2 - T) / 0.055);
        Samples[I] = int16(8500.0 * Envelope * FMath::Sin(UE_TWO_PI * T * (920.0 - 750.0 * T)));
    }
    auto* Wave = NewObject<USoundWaveProcedural>();
    Wave->SetSampleRate(Rate);
    Wave->NumChannels = 1;
    Wave->Duration = 0.2f;
    Wave->bLooping = false;
    Wave->QueueAudio(reinterpret_cast<const uint8*>(Samples.GetData()), Count * sizeof(int16));
    if (auto* Audio = UGameplayStatics::SpawnSound2D(Context, Wave))
    {
        Audio->StopDelayed(0.23f);
        UE_LOG(LogTemp, Display, TEXT("TIANMEN_LINK_TONE samples=%d volume=%.2f"), Count, FApp::GetVolumeMultiplier());
    }
}
}

struct FTianmenDeliveryDriver
{
    FTianmenDeliveryLink Link;
    FTianmenDeliveryFrame State;
    FTianmenDeliveryFeedback Feedback;
    FTianmenPedalGuard Pedals;
    TWeakObjectPtr<ATianmenGrayboxTruck> Other;
    double LastReply = FPlatformTime::Seconds();
    double LastSend = -1.0;
    double FinishedAt = 0.0;
    double LeaveAt = 0.0;
    int32 ActionId = 0;
    FString Action;
    bool bCheck = FParse::Param(FCommandLine::Get(), TEXT("TianmenDeliveryCheck"));
    bool bInputCheck = bCheck && FParse::Param(FCommandLine::Get(), TEXT("TianmenDeliveryInputCheck"));
#if WITH_DEV_AUTOMATION_TESTS
    bool bRecoveryCheck = bCheck && FParse::Param(FCommandLine::Get(), TEXT("Unattended"))
        && FParse::Param(FCommandLine::Get(), TEXT("TianmenRecoveryCheck"));
#endif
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

const FTianmenDeliveryFeedback* ATianmenGrayboxTruck::GetDeliveryFeedback() const
{
    return GetDeliveryFrame() ? &Delivery->Feedback : nullptr;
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
    const auto* Frame = GetDeliveryFrame();
    if (!Frame || !Delivery->Action.IsEmpty() || Frame->bDone || Delivery->LeaveAt) { return; }
    if (FCString::Strcmp(Action, TEXT("reconnect")) == 0)
    {
        if (!Frame->CanRetry()) { return; }
    }
    else if (FCString::Strcmp(Action, TEXT("recover")) == 0)
    {
        if (!Frame->bShared || Frame->Status != TEXT("reset_required")) { return; }
    }
    else if (Frame->InputBlocked()) { return; }
    ++Delivery->ActionId;
    Delivery->Action = Action;
}

void ATianmenGrayboxTruck::ServiceDelivery()
{
    QueueDeliveryAction(TEXT("service"));
}

void ATianmenGrayboxTruck::ReconnectDelivery()
{
    QueueDeliveryAction(TEXT("reconnect"));
}

void ATianmenGrayboxTruck::RecoverDelivery()
{
    QueueDeliveryAction(TEXT("recover"));
}

void ATianmenGrayboxTruck::BeginLeaveDelivery()
{
    if (!Delivery || Delivery->State.bDone) { LeaveDelivery(); return; }
    if (Delivery->LeaveAt) { return; }
    constexpr float Duration = 0.48f;
    Delivery->Feedback.Notice = EDriveNotice::Leaving;
    Delivery->Feedback.SignalStep = 0;
    Delivery->LeaveAt = FPlatformTime::Seconds() + Duration;
    CancelKeyboardControls();
    auto* PC = Cast<APlayerController>(GetController());
    if (PC && PC->PlayerCameraManager)
    {
        PC->PlayerCameraManager->StartCameraFade(0.f, 1.f, Duration, FLinearColor::Black, false, true);
    }
}

void ATianmenGrayboxTruck::LeaveDelivery()
{
    FPlatformMisc::RequestExitWithStatus(false, 0);
}

double ATianmenGrayboxTruck::ApplyDeliveryPose(const FTianmenDeliveryPose& Pose, ETeleportType MoveType)
{
    // The host supplies road-surface coordinates and is the sole motion authority.
    const FVector Previous = GetActorLocation();
    SetActorLocationAndRotation(Pose.RoadCm + FVector::UpVector * TianmenDrive::BodyCenterHeightCm,
        FRotator(Pose.Pitch, Pose.Yaw, 0.0), false, nullptr, MoveType);
    SpeedCmPerSecond = Pose.SpeedMps * (Pose.bReversing ? -100.0 : 100.0);
    bParkingBrake = Pose.bParked;
    // The navigation display includes only trucks which have received a road pose.
    bHasRoadSupport = true;
    if (TwinmotionCargo) { TwinmotionCargo->SetVisibility(Pose.bLoaded); }
    // An interpolated chassis moves between room clock ticks. Roll with that displacement.
    const double Distance = FVector::Dist(Previous, GetActorLocation());
    const double Travel = MoveType == ETeleportType::None && Distance < 350.0
        ? (Pose.bReversing ? -Distance : Distance) : 0.0;
    // Manual steering is drawn once per local frame below, even if UDP has no new pose.
    if (Delivery && !Delivery->bCheck) { return Travel; }
    Steering = Pose.Steer;
    if (TwinmotionVisual)
    {
        UpdateTwinmotionWheels(Travel,
            TianmenDrive::Curvature(Steering, SpeedCmPerSecond, DriveGeometry()));
    }
    return Travel;
}

void ATianmenGrayboxTruck::TickDelivery(float DeltaSeconds, const APlayerController& Player)
{
    auto& Driver = *Delivery;
    auto& Frame = Driver.State;
    const double Now = FPlatformTime::Seconds();
    double Travel = 0.0;
    if (Driver.LeaveAt && Now >= Driver.LeaveAt) { LeaveDelivery(); return; }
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
#if WITH_DEV_AUTOMATION_TESTS
            // Exercise the real key bindings in unattended local room tests only.
            if (Driver.bRecoveryCheck && (Frame.CanRetry() || Frame.Status == TEXT("reset_required")))
            {
                const FKey Key = Frame.CanRetry() ? EKeys::R : EKeys::Enter;
                if (auto* PC = Cast<APlayerController>(GetController()))
                {
                    PC->InputKey(FInputKeyEventArgs::CreateSimulated(Key, IE_Pressed, 1.f));
                    PC->InputKey(FInputKeyEventArgs::CreateSimulated(Key, IE_Released, 0.f));
                }
            }
#endif
        }
        Travel = ApplyDeliveryPose(Frame.Player(), MoveType);
        Other->ApplyDeliveryPose(Frame.Teammate(), MoveType);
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

    const auto* Local = Player.GetLocalPlayer();
    FViewport* Viewport = Local && Local->ViewportClient ? Local->ViewportClient->Viewport : nullptr;
    bool bFocused = !Driver.LeaveAt && (Driver.bCheck || (Viewport && Viewport->IsForegroundWindow()));
    const bool bAudioReady = bFocused && FApp::GetVolumeMultiplier() > 0.f;
    if (Frame.Seq && !Driver.LeaveAt && Driver.Feedback.Update(Frame, Now, bAudioReady)) { PlayLinkAlert(this); }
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
        if (Now - Driver.FinishedAt > (Driver.bAccelerated ? 0.2 : 1.2)) { LeaveDelivery(); return; }
    }

    const bool bLive = bFocused && Frame.Seq && !Frame.InputBlocked() && !Frame.bDone;
    if (!bLive) { CancelKeyboardControls(); }
    const bool bForward = Player.IsInputKeyDown(EKeys::W);
    const bool bReverse = Player.IsInputKeyDown(EKeys::S);
    const bool bPedals = Driver.Pedals.Allow(bLive, bForward || bReverse);
    ControlKeys.StepSteering(FMath::Min(double(DeltaSeconds), 0.1));
    auto Input = ControlKeys.MakeInput(bPedals && bForward, bPedals && bReverse,
        Player.IsInputKeyDown(EKeys::SpaceBar), bParkingBrake);
    if (!bLive)
    {
        Input.Throttle = Input.Steering = 0.0;
        Input.Braking = true;
    }
    if (!Driver.bCheck && Frame.Seq)
    {
        // The rim, steering dial and front wheels share this frame's keyboard angle.
        // Travel and cargo are still fully authoritative on the host.
        Steering = bFocused && Now - Driver.LastReply <= 0.35 ? Input.Steering : 0.0;
        UpdateTwinmotionWheels(Travel,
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
