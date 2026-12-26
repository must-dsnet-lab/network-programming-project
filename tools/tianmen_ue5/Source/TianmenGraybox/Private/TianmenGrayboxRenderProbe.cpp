#include "TianmenGrayboxRenderProbe.h"

#include "Camera/PlayerCameraManager.h"
#include "Components/DirectionalLightComponent.h"
#include "Components/SkyLightComponent.h"
#include "Engine/DirectionalLight.h"
#include "Engine/SkyLight.h"
#include "Engine/World.h"
#include "EngineUtils.h"
#include "GameFramework/PlayerController.h"
#include "HAL/FileManager.h"
#include "HAL/IConsoleManager.h"
#include "HAL/PlatformMisc.h"
#include "HAL/PlatformTime.h"
#include "InputKeyEventArgs.h"
#include "Misc/CommandLine.h"
#include "Misc/FileHelper.h"
#include "Misc/Parse.h"
#include "Misc/Paths.h"
#include "TimerManager.h"
#include "TianmenGrayboxGameMode.h"
#include "TianmenGrayboxTruck.h"
#include "UnrealClient.h"

namespace
{
constexpr double WarmupSeconds = 8.0;
constexpr double MeasureSeconds = 5.0;
constexpr double ScreenshotTimeoutSeconds = 12.0;

void Finish(bool bPass, const TCHAR* Message)
{
    if (bPass)
    {
        UE_LOG(LogTemp, Display, TEXT("TIANMEN_RENDER_PROBE_OK %s"), Message);
    }
    else
    {
        UE_LOG(LogTemp, Error, TEXT("TIANMEN_RENDER_PROBE_FAILED %s"), Message);
    }
    FPlatformMisc::RequestExitWithStatus(false, bPass ? 0 : 1);
}

int32 GetIntegerCVar(const TCHAR* Name)
{
    const IConsoleVariable* Variable = IConsoleManager::Get().FindConsoleVariable(Name);
    return Variable ? Variable->GetInt() : -1;
}

struct FRenderProbe : TSharedFromThis<FRenderProbe>
{
    TWeakObjectPtr<UWorld> World;
    TWeakObjectPtr<ATianmenGrayboxTruck> DrivingTruck;
    FString ViewName;
    FString Output;
    TArray<double> FrameTimesMs;
    double ReadyAt = FPlatformTime::Seconds() + WarmupSeconds;
    double LastFrame = 0.0;
    double ScreenshotDeadline = 0.0;
    int32 CapturedFrames = 0;
    int32 FrameCount = 1;
    bool bReverseDrive = false;

    FString ScreenshotPath() const
    {
        return FrameCount > 1 ? FString::Printf(TEXT("%s-%03d.png"), *Output, CapturedFrames)
            : Output + TEXT(".png");
    }

    void RequestFrame(double Now)
    {
        ScreenshotDeadline = Now + ScreenshotTimeoutSeconds;
        FScreenshotRequest::RequestScreenshot(ScreenshotPath(), false, false);
    }

    void Schedule()
    {
        if (UWorld* GameWorld = World.Get())
        {
            GameWorld->GetTimerManager().SetTimerForNextTick(
                FTimerDelegate::CreateLambda([Self = AsShared()] { Self->Tick(); }));
        }
        else
        {
            Finish(false, TEXT("World closed during render probe"));
        }
    }

    void Tick()
    {
        const double Now = FPlatformTime::Seconds();
        if (Now < ReadyAt)
        {
            Schedule();
            return;
        }
        if (ScreenshotDeadline > 0.0)
        {
            if (IFileManager::Get().FileSize(*ScreenshotPath()) > 1000)
            {
                if (++CapturedFrames == FrameCount)
                {
                    Finish(WriteReport(), TEXT("Frame capture and timing report"));
                    return;
                }
                RequestFrame(Now);
            }
            if (Now >= ScreenshotDeadline)
            {
                Finish(false, TEXT("Rendered screenshot did not arrive"));
                return;
            }
        }
        else
        {
            if (DrivingTruck.IsValid() && LastFrame == 0.0)
            {
                if (APlayerController* Player = World->GetFirstPlayerController())
                {
                    Player->InputKey(FInputKeyEventArgs(nullptr, FInputDeviceId::CreateFromInternalId(0),
                        bReverseDrive ? EKeys::S : EKeys::W, IE_Pressed, uint64(0)));
                }
            }
            if (LastFrame > 0.0)
            {
                FrameTimesMs.Add(1000.0 * (Now - LastFrame));
            }
            LastFrame = Now;
            if (Now >= ReadyAt + MeasureSeconds)
            {
                if (FrameTimesMs.Num() < 10)
                {
                    Finish(false, TEXT("Too few rendered frames to measure"));
                    return;
                }
                const double MinimumSpeedKmh = bReverseDrive ? 1.0 : 16.0;
                if (DrivingTruck.IsValid()
                    && (DrivingTruck->GetSpeedKmh() < MinimumSpeedKmh || !DrivingTruck->HasRoadSupport()))
                {
                    Finish(false, TEXT("Dashboard drive probe did not reach test speed on the road"));
                    return;
                }
                RequestFrame(Now);
            }
        }
        Schedule();
    }

    bool WriteReport()
    {
        const UWorld* GameWorld = World.Get();
        const APlayerController* Player = GameWorld ? GameWorld->GetFirstPlayerController() : nullptr;
        const APlayerCameraManager* Camera = Player ? Player->PlayerCameraManager : nullptr;
        if (!Camera)
        {
            return false;
        }
        const FVector Eye = Camera->GetCameraLocation();
        const FRotator Aim = Camera->GetCameraRotation();
        FrameTimesMs.Sort();
        const auto Percentile = [this](const double Fraction)
        {
            return FrameTimesMs[FMath::Clamp(FMath::CeilToInt(Fraction * FrameTimesMs.Num()) - 1,
                0, FrameTimesMs.Num() - 1)];
        };
        const double SpeedKmh = DrivingTruck.IsValid() ? DrivingTruck->GetSpeedKmh() : 0.0;
        const FString Report = FString::Printf(
            TEXT("{\n  \"view\": \"%s\",\n  \"samples\": %d,\n")
            TEXT("  \"speed_kmh\": %.2f,\n")
            TEXT("  \"frame_ms_p50\": %.3f,\n  \"frame_ms_p95\": %.3f,\n  \"frame_ms_max\": %.3f,\n")
            TEXT("  \"camera_cm\": [%.3f, %.3f, %.3f],\n  \"pitch_yaw_roll\": [%.3f, %.3f, %.3f],\n")
            TEXT("  \"fov_deg\": %.3f,\n  \"gi\": %d,\n  \"reflection\": %d,\n  \"virtual_shadows\": %d,\n")
            TEXT("  \"mesh_distance_fields\": %d,\n  \"lumen_hardware_rt\": %d\n}\n"),
            *ViewName, FrameTimesMs.Num(), SpeedKmh, Percentile(0.50), Percentile(0.95), FrameTimesMs.Last(),
            Eye.X, Eye.Y, Eye.Z, Aim.Pitch, Aim.Yaw, Aim.Roll, Camera->GetFOVAngle(),
            GetIntegerCVar(TEXT("r.DynamicGlobalIlluminationMethod")), GetIntegerCVar(TEXT("r.ReflectionMethod")),
            GetIntegerCVar(TEXT("r.Shadow.Virtual.Enable")), GetIntegerCVar(TEXT("r.GenerateMeshDistanceFields")),
            GetIntegerCVar(TEXT("r.Lumen.HardwareRayTracing")));
        return FFileHelper::SaveStringToFile(Report, *(Output + TEXT(".json")), FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM);
    }
};
}

bool TryStartTianmenRenderProbe(ATianmenGrayboxGameMode& Mode, ATianmenGrayboxTruck* Truck,
    TFunctionRef<void(FName)> AimView)
{
    FString View;
    if (!FParse::Value(FCommandLine::Get(), TEXT("TianmenRenderProbe="), View))
    {
        return false;
    }
    const bool bDrive = View == TEXT("DashboardDrive");
    const bool bReverseDrive = View == TEXT("DashboardTaskReverse");
    const bool bNight = View == TEXT("DashboardNight") || View == TEXT("MirrorRightNight");
    const bool bShade = View == TEXT("DashboardShade") || View == TEXT("MirrorRightShade");
    const bool bStraight = View == TEXT("DriverStraight") || View == TEXT("Dashboard")
        || View == TEXT("DashboardRight") || bDrive || bNight || bShade || bReverseDrive
        || View == TEXT("DashboardTaskExample") || View == TEXT("DashboardTaskParked");
    const bool bBay = View == TEXT("DashboardBay");
    const bool bCabView = bStraight || bBay || View == TEXT("DashboardHairpin") || View == TEXT("Driver")
        || View == TEXT("MirrorLeft") || View == TEXT("MirrorRight");
    const bool bOverview = View == TEXT("Overview") || View == TEXT("OverviewInspect");
    const bool bChaseOrbit = View == TEXT("ChaseOrbit") || View == TEXT("TruckFront");
    FString Output;
    if (!Truck || !FParse::Value(FCommandLine::Get(), TEXT("TianmenRenderProbeOutput="), Output)
        || Output.IsEmpty() || FPaths::IsRelative(Output)
        || (!bCabView && !bOverview && !bChaseOrbit && View != TEXT("Hairpin") && View != TEXT("Station")))
    {
        Finish(false, TEXT("Expected a documented Tianmen camera and an absolute output stem"));
        return true;
    }

    FName Scenario(TEXT("Hairpin"));
    if (bStraight || View == TEXT("TruckFront"))
    {
        Scenario = TEXT("Start");
    }
    else if (View == TEXT("Station"))
    {
        Scenario = TEXT("Summit");
    }
    else if (bBay)
    {
        Scenario = TEXT("BayTest");
    }
    Mode.OpenScenario(Truck, Scenario);
    if (Mode.GetScenario() != Scenario || !Truck->HasRoadSupport()
        || !IFileManager::Get().MakeDirectory(*FPaths::GetPath(Output), true))
    {
        Finish(false, TEXT("Could not place the truck or create the probe output directory"));
        return true;
    }
    if (bCabView || bOverview || bChaseOrbit)
    {
        AimView(FName(*View));
        if (Truck->IsInCabView() != bCabView || Truck->IsInOverview() != bOverview)
        {
            Finish(false, TEXT("Could not enter the requested truck camera view"));
            return true;
        }
    }
    if (bNight || bShade)
    {
        for (TActorIterator<ADirectionalLight> Light(Mode.GetWorld()); Light; ++Light)
        {
            auto* Sun = Cast<UDirectionalLightComponent>(Light->GetLightComponent());
            Sun->SetIntensity(Sun->Intensity * (bNight ? 0.005f : 0.045f));
        }
        for (TActorIterator<ASkyLight> Light(Mode.GetWorld()); Light; ++Light)
        {
            auto* Sky = Light->GetLightComponent();
            Sky->SetIntensity(Sky->Intensity * (bNight ? 0.045f : 0.35f));
        }
    }
    if (FPaths::FileExists(Output + (bDrive ? TEXT("-000.png") : TEXT(".png")))
        || FPaths::FileExists(Output + TEXT(".json")))
    {
        Finish(false, TEXT("Probe output already exists"));
        return true;
    }
    const TSharedRef<FRenderProbe> Probe = MakeShared<FRenderProbe>();
    Probe->World = Mode.GetWorld();
    if (bDrive || bReverseDrive) { Probe->DrivingTruck = Truck; }
    Probe->FrameCount = bDrive ? 24 : 1;
    Probe->bReverseDrive = bReverseDrive;
    Probe->ViewName = View;
    Probe->Output = FPaths::ConvertRelativePathToFull(Output);
    Probe->Schedule();
    return true;
}
