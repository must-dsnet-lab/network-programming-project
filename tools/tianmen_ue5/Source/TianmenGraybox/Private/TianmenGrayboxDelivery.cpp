#include "TianmenGrayboxTruck.h"

#include "AudioDevice.h"
#include "Camera/PlayerCameraManager.h"
#include "Components/AudioComponent.h"
#include "Components/StaticMeshComponent.h"
#include "InputKeyEventArgs.h"
#include "Engine/GameViewportClient.h"
#include "Engine/LocalPlayer.h"
#include "Engine/World.h"
#include "GameFramework/PlayerController.h"
#include "HAL/IConsoleManager.h"
#include "Kismet/GameplayStatics.h"
#include "Misc/App.h"
#include "Misc/CommandLine.h"
#include "Scalability.h"
#include "Sound/SoundWaveProcedural.h"
#include "TianmenDeliveryFeedback.h"
#include "TianmenDeliveryLink.h"
#include "TianmenDeliveryMenu.h"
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
    FTianmenDeliveryMenu Menu;
    bool bOfferRecovery = false;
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
    bool bTestRecoveryKey = false;
    bool bPauseCheck = bCheck && FParse::Param(FCommandLine::Get(), TEXT("Unattended"))
        && FParse::Param(FCommandLine::Get(), TEXT("TianmenPauseCheck"));
    int32 PauseFrame = 0;
    double FrozenAt = 0.0;
#endif
    bool bAccelerated = bCheck && !bInputCheck && !FParse::Param(FCommandLine::Get(), TEXT("TianmenDeliveryRealtime"));
    IConsoleVariable* ShadowBias = nullptr;
    bool bClosePass = false;
    bool bSimulateBlur = false;
    bool bAwaiting = false;
    TArray<float> SharedFrameTimes;
    FString Screenshot;

    void RefreshShadowBias();
    void ApplyMenuSettings(UWorld& World);
};

const FTianmenDeliveryFrame* ATianmenGrayboxTruck::GetDeliveryFrame() const
{
    return Delivery && Delivery->State.Seq > 0 ? &Delivery->State : nullptr;
}

const FTianmenDeliveryFeedback* ATianmenGrayboxTruck::GetDeliveryFeedback() const
{
    return GetDeliveryFrame() ? &Delivery->Feedback : nullptr;
}

void FTianmenDeliveryDriver::RefreshShadowBias()
{
    ShadowBias = nullptr;
    bClosePass = false;
    // Two full Twin trucks passing at arm's length overflow the non-Nanite marking
    // queue at Epic's -1.5. Only tune the standalone delivery process, respecting overrides.
    if (!GIsEditor)
    {
        IConsoleVariable* Bias = IConsoleManager::Get().FindConsoleVariable(
            TEXT("r.Shadow.Virtual.ResolutionLodBiasDirectional"));
        if (Bias && (Bias->GetFlags() & ECVF_SetByMask) == ECVF_SetByScalability && Bias->GetFloat() == -1.5f)
        {
            Bias->Set(-1.25f, ECVF_SetByScalability);
            ShadowBias = Bias;
            UE_LOG(LogTemp, Display, TEXT("TIANMEN_DELIVERY_SHADOW directional_bias=%.2f"), Bias->GetFloat());
        }
    }
}

void FTianmenDeliveryDriver::ApplyMenuSettings(UWorld& World)
{
    if (Menu.Quality != Menu.DraftQuality)
    {
        Scalability::FQualityLevels Levels;
        Levels.SetFromSingleQualityLevel(Menu.DraftQuality);
        Levels.ResolutionQuality = 100.f;
        Scalability::SetQualityLevels(Levels);
        Menu.Quality = Menu.DraftQuality;
        RefreshShadowBias();
    }
    if (Menu.Volume != Menu.DraftVolume)
    {
        if (FAudioDeviceHandle Audio = World.GetAudioDevice())
        {
            Audio->SetTransientPrimaryVolume(Menu.DraftVolume * .01f);
            Menu.Volume = Menu.DraftVolume;
        }
    }
    Menu.Back();
}

bool ATianmenGrayboxTruck::StartDelivery(ATianmenGrayboxTruck* Other, const FTianmenDeliveryOptions& Options)
{
    auto Driver = MakeShared<FTianmenDeliveryDriver>();
    if (!Driver->Link.Open(Options)) { return false; }
    UE_LOG(LogTemp, Display, TEXT("TIANMEN_DELIVERY_SEAT player=%s route=%s difficulty=%s"),
        Options.bPlayerB ? TEXT("B") : TEXT("A"), *Options.Route, *Options.Difficulty);
    Driver->RefreshShadowBias();
    // The launcher overrides the preset's screen percentage with native resolution.
    // GetSingleQualityLevel therefore reports custom even for the named presets.
    Driver->Menu.Quality = Scalability::GetQualityLevels().ViewDistanceQuality;
    int32 LaunchVolume = 100;
    if (LexTryParseString(LaunchVolume, *FPlatformMisc::GetEnvironmentVariable(TEXT("ROVER_TIANMEN_VOLUME"))))
    {
        Driver->Menu.Volume = FMath::Clamp(LaunchVolume, 0, 100);
    }
    Driver->Other = Other;
    Driver->Menu.bDual = Options.bShared && FParse::Param(FCommandLine::Get(), TEXT("TianmenDual"));
    Driver->Menu.bOnline = Options.bShared && !Driver->Menu.bDual;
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
    if (!Frame || !Delivery->Action.IsEmpty() || Frame->bDone || Delivery->LeaveAt || DeliveryMenu()) { return; }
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

const FTianmenDeliveryMenu* ATianmenGrayboxTruck::DeliveryMenu() const
{
    return Delivery && (Delivery->Menu.IsOpen() || Delivery->Menu.bPeerMenu) ? &Delivery->Menu : nullptr;
}

void ATianmenGrayboxTruck::SetDeliveryMenuOpen(bool bOpen)
{
    auto& Menu = Delivery->Menu;
    using EPage = FTianmenDeliveryMenu::EPage;
    Delivery->bOfferRecovery = false;
    Menu.Show(!bOpen ? EPage::Hidden : Menu.CanOfferRecovery(Delivery->State) ? EPage::Recovery : EPage::Main);
    CancelKeyboardControls();
    Delivery->Pedals.Allow(false, false);
    if (auto* PC = Cast<APlayerController>(GetController()))
    {
        PC->SetShowMouseCursor(bOpen);
        if (bOpen)
        {
            PC->SetInputMode(FInputModeGameAndUI().SetHideCursorDuringCapture(false)
                .SetLockMouseToViewportBehavior(EMouseLockMode::DoNotLock));
            PC->GetMousePosition(Menu.LastMouse.X, Menu.LastMouse.Y);
        }
        else { PC->SetInputMode(FInputModeGameOnly()); }
    }
    UE_LOG(LogTemp, Display, TEXT("TIANMEN_DELIVERY_MENU open=%d online=%d dual=%d elapsed=%.2f"),
        int(bOpen), int(Menu.bOnline), int(Menu.bDual), Delivery->State.ElapsedS);
}

bool ATianmenGrayboxTruck::HandleDeliveryMenuKey(const FKey& Key, EInputEvent Event)
{
    if (!Delivery || Event == IE_Released || Delivery->State.bDone) { return false; }
    auto& Menu = Delivery->Menu;
    if (Menu.bPeerMenu || Delivery->LeaveAt) { return true; }
    if (Event != IE_Pressed) { return Menu.IsOpen(); }
    // Keyboard selection owns the highlight until the pointer actually moves.
    // Latch even on page changes, since a mouse sample may still be waiting for Tick.
    if (Menu.IsOpen() && (Key == EKeys::Escape || Key == EKeys::Enter || Key == EKeys::Up
        || Key == EKeys::Down || Key == EKeys::Left || Key == EKeys::Right))
    {
        if (auto* PC = Cast<APlayerController>(GetController()))
        {
            PC->GetMousePosition(Menu.LastMouse.X, Menu.LastMouse.Y);
        }
    }
    if (Key == EKeys::Escape)
    {
        if (!GetDeliveryFrame() || Delivery->Action == TEXT("restart")) { return true; }
        if (Menu.IsOpen() && Menu.Page != FTianmenDeliveryMenu::EPage::Main
            && Menu.Page != FTianmenDeliveryMenu::EPage::Recovery) { Menu.Back(); }
        else { SetDeliveryMenuOpen(!Menu.IsOpen()); }
        return true;
    }
    if (!Menu.IsOpen()) { return false; }
    if (Delivery->Action == TEXT("restart")) { return true; }
    if (Menu.Page == FTianmenDeliveryMenu::EPage::Recovery && Key == EKeys::R)
    {
        if (Delivery->State.CanRetry() && Delivery->Action.IsEmpty())
        {
            SetDeliveryMenuOpen(false);
            ReconnectDelivery();
        }
        return true;
    }
    if (Key == EKeys::Up || Key == EKeys::Down || Key == EKeys::Left || Key == EKeys::Right)
    {
        Menu.Move(Key == EKeys::Up || Key == EKeys::Left ? -1 : 1, Key == EKeys::Left || Key == EKeys::Right);
        return true;
    }
    if (Key == EKeys::LeftMouseButton)
    {
        auto* PC = Cast<APlayerController>(GetController());
        if (!PC || !PC->GetMousePosition(Menu.LastMouse.X, Menu.LastMouse.Y)) { return true; }
        const int32 Clicked = Menu.Hit(ViewportSize(), Menu.LastMouse);
        if (Clicked == INDEX_NONE) { return true; }
        Menu.Selected = Clicked;
    }
    else if (Key != EKeys::Enter) { return true; }
    using EChoice = FTianmenDeliveryMenu::EChoice;
    const auto Choice = Menu.Activate();
    if (Choice == EChoice::RecoverLink && Menu.CanOfferRecovery(Delivery->State) && Delivery->Action.IsEmpty())
    {
        SetDeliveryMenuOpen(false);
        if (Delivery->State.CanRetry()) { ReconnectDelivery(); }
        else { RecoverDelivery(); }
    }
    else if (Choice == EChoice::Apply)
    {
        Delivery->ApplyMenuSettings(*GetWorld());
    }
    else if (Choice == EChoice::Restart)
    {
        // Keep the menu open until the host acknowledges this action ID.
        if (!Menu.bOnline && Delivery->Action.IsEmpty() && !Delivery->State.InputBlocked())
        {
            ++Delivery->ActionId;
            Delivery->Action = TEXT("restart");
        }
    }
    else if (Choice == EChoice::Resume || Choice == EChoice::Leave)
    {
        SetDeliveryMenuOpen(false);
        if (Choice == EChoice::Leave) { BeginLeaveDelivery(); }
    }
    return true;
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

FTransform FTianmenDeliveryPose::ChassisTransform() const
{
    // Positive UE roll lowers local +Y (right). On the pavement keep the original
    // vertical offset. During a fall the pivot must stay at the supplied base.
    const FQuat Orientation = FRotator(Pitch, Yaw, Roll).Quaternion();
    const FVector Up = UsesBaseAnchor() ? Orientation.GetUpVector() : FVector::UpVector;
    return FTransform(Orientation, RoadCm + Up * TianmenDrive::BodyCenterHeightCm);
}

double ATianmenGrayboxTruck::ApplyDeliveryPose(const FTianmenDeliveryPose& Pose, ETeleportType MoveType)
{
    // The host supplies road-surface coordinates and is the sole motion authority.
    const FTransform Previous = GetActorTransform();
    const FTransform ChassisPose = Pose.ChassisTransform();
    SetActorLocationAndRotation(ChassisPose.GetLocation(), ChassisPose.GetRotation(), false, nullptr, MoveType);
    SpeedCmPerSecond = Pose.SpeedMps * (Pose.bReversing ? -100.0 : 100.0);
    bParkingBrake = Pose.bParked;
    // The navigation display includes only trucks which have received a road pose.
    bHasRoadSupport = true;
    if (TwinmotionCargo) { TwinmotionCargo->SetVisibility(Pose.bLoaded); }
    // An interpolated chassis moves between room clock ticks. Roll with that displacement.
    const double Distance = FVector::Dist(Previous.GetLocation(), GetActorLocation());
    double Travel = MoveType == ETeleportType::None && Distance < 350.0
        ? (Pose.bReversing ? -Distance : Distance) : 0.0;
    if (Pose.UsesBaseAnchor() && MoveType == ETeleportType::None && Distance < 350.0)
    {
        // Neither a vertical drop nor rotating around the anchor spins the wheels.
        const FVector OldBase = Previous.TransformPosition(-FVector::UpVector * TianmenDrive::BodyCenterHeightCm);
        Travel = FVector::DotProduct(Pose.RoadCm - OldBase, FRotator(0.0, Pose.Yaw, 0.0).Vector());
    }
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
        if (Frame.ActionAck == Driver.ActionId)
        {
            if (Driver.Action == TEXT("restart"))
            {
                ControlKeys = {};
                Driver.Feedback = {};
                SetDeliveryMenuOpen(false);
            }
            Driver.Action.Reset();
        }
        Driver.Menu.bPeerMenu = Driver.Menu.bDual && Frame.Status == TEXT("paused");
        if (Driver.Menu.IsOpen() && (Frame.bDone || Driver.Menu.bPeerMenu
            || (Frame.Status != PreviousStatus && (Frame.LinkLost()
                || Driver.Menu.Page == FTianmenDeliveryMenu::EPage::Recovery || Driver.Menu.bFromRecovery))))
        {
            SetDeliveryMenuOpen(false);
        }
        if (Frame.bShared && (MoveType == ETeleportType::TeleportPhysics || Frame.Status != PreviousStatus))
        {
            UE_LOG(LogTemp, Display, TEXT("TIANMEN_SHARED seat=%s status=%s"), Frame.bPlayerB ? TEXT("B") : TEXT("A"),
                Frame.Status.IsEmpty() ? TEXT("live") : *Frame.Status);
            Driver.bOfferRecovery = Driver.Menu.CanOfferRecovery(Frame);
        }
        Travel = ApplyDeliveryPose(Frame.Player(), MoveType);
        Other->ApplyDeliveryPose(Frame.Teammate(), MoveType);
        if (Driver.bCheck && !Driver.FinishedAt)
        {
            const auto ReportFall = [&Frame](const TCHAR* SeatName, const FTianmenDeliveryPose& Pose,
                const ATianmenGrayboxTruck& Truck)
            {
                if (!Pose.UsesBaseAnchor()) { return; }
                const FTransform Body = Truck.GetActorTransform();
                const FRotator Actual = Body.Rotator();
                const FVector Base = Body.TransformPosition(-FVector::UpVector * TianmenDrive::BodyCenterHeightCm);
                UE_LOG(LogTemp, Display, TEXT("TIANMEN_DELIVERY_FALL seq=%d role=%s pitch_deg=%.6f roll_deg=%.6f base_error_cm=%.6f z_cm=%.6f done=%d"),
                    Frame.Seq, SeatName, Actual.Pitch, Actual.Roll, FVector::Dist(Base, Pose.RoadCm), Base.Z, int(Frame.bDone));
            };
            ReportFall(Frame.bPlayerB ? TEXT("B") : TEXT("A"), Frame.Player(), *this);
            ReportFall(Frame.bPlayerB ? TEXT("A") : TEXT("B"), Frame.Teammate(), *Other);
        }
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
#if WITH_DEV_AUTOMATION_TESTS
        if (Driver.bPauseCheck && Frame.ElapsedS >= 6.0)
        {
            auto* PC = CastChecked<APlayerController>(GetController());
            const auto Press = [PC](FKey Key)
            {
                PC->InputKey(FInputKeyEventArgs::CreateSimulated(Key, IE_Pressed, 1.f));
                PC->InputKey(FInputKeyEventArgs::CreateSimulated(Key, IE_Released, 0.f));
            };
            const int32 N = ++Driver.PauseFrame;
            if (N == 1) { Driver.FrozenAt = Frame.ElapsedS; Press(EKeys::Escape); }
            if (N == 7) { Press(EKeys::Down); Press(EKeys::Down); Press(EKeys::Enter); }
            if (N == 16 || N == 23) { Press(EKeys::Escape); Press(EKeys::Down); Press(EKeys::Enter); }
            if (N == 30) { Press(EKeys::Enter); } // Default cancels leaving.
            if (N == 31) { Press(EKeys::Down); Press(EKeys::Enter); } // Wrap to Resume.
            using EPage = FTianmenDeliveryMenu::EPage;
            const auto Expected = N < 7 ? EPage::Main : N < 16 ? EPage::Keys : N < 23 ? EPage::Settings
                : N < 30 ? EPage::Leave : N == 30 ? EPage::Main : EPage::Hidden;
            if (Driver.Menu.Page != Expected || (N <= 31 && Frame.ElapsedS != Driver.FrozenAt) || N > 39)
            {
                UE_LOG(LogTemp, Error, TEXT("TIANMEN_PAUSE_FAILED frame=%d elapsed=%.3f"), N, Frame.ElapsedS);
                FPlatformMisc::RequestExitWithStatus(false, 1);
                return;
            }
            if ((N == 5 || N == 13 || N == 20 || N == 27) && !Driver.Screenshot.IsEmpty())
            {
                const TCHAR* Suffix = N == 13 ? TEXT("-keys.png") : N == 20 ? TEXT("-settings.png") : TEXT("-leave.png");
                const FString File = N == 5 ? Driver.Screenshot : Driver.Screenshot.Replace(TEXT(".png"), Suffix);
                FScreenshotRequest::RequestScreenshot(File, false, false);
            }
            if (N >= 33 && Frame.ElapsedS > Driver.FrozenAt)
            {
                UE_LOG(LogTemp, Display, TEXT("TIANMEN_PAUSE_OK frozen=%.3f resumed=%.3f"), Driver.FrozenAt, Frame.ElapsedS);
                LeaveDelivery();
                return;
            }
        }
#endif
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
    // Keep the signal animation and alert intact. Offer only an actionable
    // local fault, once per transition. Esc can still reveal the cab.
    if (Driver.bOfferRecovery && Driver.Menu.CanOfferRecovery(Frame) && !Driver.Menu.IsOpen()
        && bFocused && Driver.Feedback.SignalStep == 0 && Driver.Action.IsEmpty())
    {
        SetDeliveryMenuOpen(true);
#if WITH_DEV_AUTOMATION_TESTS
        Driver.bTestRecoveryKey = Driver.bRecoveryCheck;
        FString File;
        if (Driver.bRecoveryCheck && FParse::Value(FCommandLine::Get(), TEXT("TianmenDeliveryScreenshot="), File)
            && File.EndsWith(TEXT(".png")))
        {
            FScreenshotRequest::RequestScreenshot(File.LeftChop(4)
                + (Frame.CanRetry() ? TEXT("-retry.png") : TEXT("-reset.png")), false, false);
        }
#endif
    }
#if WITH_DEV_AUTOMATION_TESTS
    else if (Driver.bTestRecoveryKey)
    {
        Driver.bTestRecoveryKey = false;
        if (Driver.Menu.Page == FTianmenDeliveryMenu::EPage::Recovery)
        {
            const FKey Key = Frame.CanRetry() ? EKeys::R : EKeys::Enter;
            if (auto* PC = Cast<APlayerController>(GetController()))
            {
                PC->InputKey(FInputKeyEventArgs::CreateSimulated(Key, IE_Pressed, 1.f));
                PC->InputKey(FInputKeyEventArgs::CreateSimulated(Key, IE_Released, 0.f));
            }
        }
    }
#endif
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

    if (Driver.Menu.IsOpen() && bFocused)
    {
        FVector2D Mouse;
        if (Player.GetMousePosition(Mouse.X, Mouse.Y))
        {
            Driver.Menu.Hover(ViewportSize(), Mouse);
        }
    }
    const bool bLive = bFocused && Frame.Seq && !Frame.InputBlocked() && !Frame.bDone && !Driver.Menu.IsOpen();
    if (!bLive) { CancelKeyboardControls(); }
    const bool bForward = Player.IsInputKeyDown(EKeys::W);
    const bool bReverse = Player.IsInputKeyDown(EKeys::S);
    const bool bPedals = Driver.Pedals.Allow(bLive, bForward || bReverse);
    const bool bFrozen = DeliveryMenu() && !Driver.Menu.bOnline;
    if (!bFrozen) { ControlKeys.StepSteering(FMath::Min(double(DeltaSeconds), 0.1)); }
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
        if (!bFrozen) { Steering = bFocused && Now - Driver.LastReply <= 0.35 ? Input.Steering : 0.0; }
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
        bFocused, Driver.ActionId, Driver.Action, Frame.bDone, Driver.Menu.IsOpen());
    Driver.bAwaiting = true;
    Driver.LastSend = Now;
}
