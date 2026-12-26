#include "TianmenMenuScene.h"

#include "Camera/CameraComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Engine/Engine.h"
#include "Engine/GameViewportClient.h"
#include "Engine/DirectionalLight.h"
#include "EngineUtils.h"
#include "Engine/World.h"
#include "HAL/PlatformMemory.h"
#include "HAL/PlatformMisc.h"
#include "TimerManager.h"
#include "UnrealClient.h"

namespace
{
// Matches tianmen_backdrop.py. One BGRA slot, handed back only after the
// desktop has copied it. No video frames touch disk or leave this machine.
constexpr int32 MaxPixels = 2560 * 1600;
struct FMenuHeader
{
    volatile int32 Heartbeat, Stop, Yaw, Elevation, Empty;
    int32 Width, Height;
    volatile int32 Serial, Received;
};
static_assert(sizeof(FMenuHeader) == 36);

struct FMenuScene : TSharedFromThis<FMenuScene>
{
    FPlatformMemory::FSharedMemoryRegion* Region = nullptr;
    TWeakObjectPtr<UCameraComponent> Camera;
    TWeakObjectPtr<UStaticMeshComponent> Cargo;
    FDelegateHandle Listener;
    double LastUpdate = FPlatformTime::Seconds();
    int32 LastPulse = 0;
    int32 Settle = 0;
    int32 Yaw = -10000, Elevation = 0, Empty = 0;
    bool bFirst = true;

    ~FMenuScene()
    {
        UGameViewportClient::OnScreenshotCaptured().Remove(Listener);
        if (Region) { FPlatformMemory::UnmapNamedSharedMemoryRegion(Region); }
    }

    FMenuHeader* Shared() const { return static_cast<FMenuHeader*>(Region->GetAddress()); }

    void Publish(int32 W, int32 H, const TArray<FColor>& Pixels)
    {
        FMenuHeader* Header = Shared();
        if (W <= 0 || H <= 0 || int64(W) * H > MaxPixels || Pixels.Num() != W * H
            || Header->Received != Header->Serial) { return; }
        Header->Width = W;
        Header->Height = H;
        FMemory::Memcpy(Header + 1, Pixels.GetData(), Pixels.Num() * sizeof(FColor));
        FPlatformMisc::MemoryBarrier();
        Header->Serial = Header->Serial + 1;
    }

    void Tick()
    {
        UCameraComponent* Lens = Camera.Get();
        UWorld* World = Lens ? Lens->GetWorld() : nullptr;
        UGameViewportClient* Viewport = World ? World->GetGameViewport() : nullptr;
        FMenuHeader* Header = Shared();
        if (Header->Heartbeat != LastPulse)
        {
            LastUpdate = FPlatformTime::Seconds();
            LastPulse = Header->Heartbeat;
        }
        if (!Viewport || Header->Stop || FPlatformTime::Seconds() - LastUpdate > 20.)
        {
            FPlatformMisc::RequestExit(false);
            return;
        }
        // Only camera or cargo input can recompose this view. The visibility
        // of the menu is deliberately absent from the data shared with UE.
        if (Yaw != Header->Yaw || Elevation != Header->Elevation || Empty != Header->Empty)
        {
            Yaw = Header->Yaw;
            Elevation = Header->Elevation;
            Empty = Header->Empty;
            if (Cargo.IsValid()) { Cargo->SetVisibility(Empty == 0); }
            Viewport->bDisableWorldRendering = false;
            const AActor* Truck = Lens->GetOwner();
            const FVector Center = Truck->GetActorLocation() - FVector(0, 0, 26);
            const double Angle = Truck->GetActorRotation().Yaw + Yaw * .1;
            const FRotator Orbit(-FMath::Clamp(Elevation * .1, 6., 35.), Angle, 0);
            const FVector Eye = Center - Orbit.Vector() * 1410.;
            // Aim a little left to leave room for the A-layout menu.
            Lens->SetWorldLocationAndRotation(Eye, FRotator(Orbit.Pitch, Angle - 8.7, 0));
            Settle = bFirst ? 54 : 10;
            bFirst = false;
        }
        if (Settle > 0)
        {
            if (Header->Received == Header->Serial && (Settle <= 11 || Settle == 28 || Settle == 42))
            {
                FScreenshotRequest::RequestScreenshot(false);
            }
            if (Settle > 1 || Header->Received == Header->Serial) { --Settle; }
        }
        else
        {
            Viewport->bDisableWorldRendering = true;
        }
        World->GetTimerManager().SetTimerForNextTick(
            FTimerDelegate::CreateLambda([Self = AsShared()] { Self->Tick(); }));
    }
};
}

void StartTianmenMenuScene(UCameraComponent& Camera, UStaticMeshComponent* Cargo, const FString& Channel)
{
    const TSharedRef<FMenuScene> Scene = MakeShared<FMenuScene>();
    FGuid Id;
    if (FGuid::ParseExact(Channel, EGuidFormats::DigitsWithHyphensInBraces, Id))
    {
        Scene->Region = FPlatformMemory::MapNamedSharedMemoryRegion(Channel, false,
            FPlatformMemory::ESharedMemoryAccess::Read | FPlatformMemory::ESharedMemoryAccess::Write,
            sizeof(FMenuHeader) + MaxPixels * sizeof(FColor));
    }
    if (!Scene->Region)
    {
        UE_LOG(LogTemp, Error, TEXT("Cannot open Tianmen menu surface"));
        FPlatformMisc::RequestExitWithStatus(false, 1);
        return;
    }
    GEngine->SetMaxFPS(30.f);
    for (TActorIterator<ADirectionalLight> Sun(Camera.GetWorld()); Sun; ++Sun)
    {
        Sun->SetActorRotation(FRotator(-39., Camera.GetOwner()->GetActorRotation().Yaw + 130., 0.));
    }
    Camera.SetFieldOfView(56.f);
    Camera.bOverrideAspectRatioAxisConstraint = true;
    Camera.AspectRatioAxisConstraint = AspectRatio_MaintainXFOV;
    Camera.PostProcessSettings.bOverride_MotionBlurAmount = true;
    Camera.PostProcessSettings.MotionBlurAmount = 0.f;
    Scene->Camera = &Camera;
    Scene->Cargo = Cargo;
    Scene->Listener = UGameViewportClient::OnScreenshotCaptured().AddSP(Scene, &FMenuScene::Publish);
    Scene->Tick();
}
