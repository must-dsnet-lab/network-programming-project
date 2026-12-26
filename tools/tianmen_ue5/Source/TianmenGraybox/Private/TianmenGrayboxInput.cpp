#include "TianmenGrayboxInput.h"

#include "TianmenGrayboxPlayerController.h"

#include "Engine/GameViewportClient.h"
#include "Engine/LocalPlayer.h"
#include "HAL/PlatformTime.h"
#include "InputCoreTypes.h"
#include "InputKeyEventArgs.h"
#include "TianmenGrayboxTruck.h"
#include "UnrealClient.h"

#if PLATFORM_WINDOWS
#include "Windows/WindowsHWrapper.h"
#endif

namespace
{
using TianmenDrive::KeyboardKey;

KeyboardKey FindControl(const FKey& Key)
{
    if (Key == EKeys::A) { return KeyboardKey::SteerLeft; }
    if (Key == EKeys::D) { return KeyboardKey::SteerRight; }
    if (Key == EKeys::RightMouseButton) { return KeyboardKey::HoldSteering; }
    if (Key == EKeys::LeftShift) { return KeyboardKey::LeftShift; }
    if (Key == EKeys::RightShift) { return KeyboardKey::RightShift; }
    return KeyboardKey::Count;
}

double ResolveEventSeconds(uint64 TickTimestamp)
{
    const double Now = FPlatformTime::Seconds();
    if (TickTimestamp == 0)
    {
        return Now;
    }
    const double Event = FPlatformTime::ToSeconds64(TickTimestamp) + FPlatformTime::GetSecondsTimeOffset();
    // Both the raw input event and the truck tick must use the same clock origin.
    return Event <= Now && Event >= Now - 5.0 ? Event : Now;
}

bool IsSteeringHoldDown(const FViewport& Viewport)
{
#if PLATFORM_WINDOWS
    // Window activation can clear the viewport state while the mouse button is still held.
    if (!Viewport.IsForegroundWindow())
    {
        return false;
    }
    const int MouseButton = ::GetSystemMetrics(SM_SWAPBUTTON) ? VK_LBUTTON : VK_RBUTTON;
    return (::GetAsyncKeyState(MouseButton) & 0x8000) != 0;
#else
    return Viewport.KeyState(EKeys::RightMouseButton);
#endif
}
}

bool ATianmenGrayboxPlayerController::InputKey(const FInputKeyEventArgs& Params)
{
    if (ATianmenGrayboxTruck* Truck = Cast<ATianmenGrayboxTruck>(GetPawn()))
    {
        if (Truck->HandleDeliveryMenuKey(Params.Key, Params.Event)) { return true; }
    }
    // Keep normal UE input state for propulsion, camera and scenario keys.
    const bool bEngineHandled = Super::InputKey(Params);
    const KeyboardKey Control = FindControl(Params.Key);
    const bool bPressed = Params.Event == IE_Pressed
        || (Control == KeyboardKey::HoldSteering && Params.Event == IE_DoubleClick);
    if (Control == KeyboardKey::Count || (!bPressed && Params.Event != IE_Released))
    {
        return bEngineHandled;
    }
    if (ATianmenGrayboxTruck* Truck = Cast<ATianmenGrayboxTruck>(GetPawn()))
    {
        if (Truck->IsInOverview() && Control == KeyboardKey::HoldSteering)
        {
            return true;
        }
        const double EventSeconds = ResolveEventSeconds(Params.EventTimestamp);
        if (!Truck->IsInOverview() && Params.Viewport != nullptr
            && (Control == KeyboardKey::SteerLeft || Control == KeyboardKey::SteerRight))
        {
            Truck->SetKeyboardControl(KeyboardKey::HoldSteering, IsSteeringHoldDown(*Params.Viewport), EventSeconds);
        }
        Truck->SetKeyboardControl(Control, bPressed, EventSeconds);
        return true;
    }
    return bEngineHandled;
}

void ATianmenGrayboxPlayerController::PostProcessInput(float DeltaTime, bool bGamePaused)
{
    Super::PostProcessInput(DeltaTime, bGamePaused);
#if PLATFORM_WINDOWS
    ATianmenGrayboxTruck* Truck = Cast<ATianmenGrayboxTruck>(GetPawn());
    if (Truck == nullptr || !Truck->ControlKeys.IsHoldingSteering())
    {
        return;
    }

    const ULocalPlayer* LocalPlayer = GetLocalPlayer();
    const UGameViewportClient* ViewportClient = LocalPlayer == nullptr ? nullptr : LocalPlayer->ViewportClient.Get();
    // A button received through physical-state recovery may not have a matching UE release event.
    if (ViewportClient != nullptr && ViewportClient->Viewport != nullptr
        && !IsSteeringHoldDown(*ViewportClient->Viewport))
    {
        Truck->SetKeyboardControl(KeyboardKey::HoldSteering, false, FPlatformTime::Seconds());
    }
#endif
}

void ATianmenGrayboxPlayerController::FlushPressedKeys()
{
    Super::FlushPressedKeys();
    if (ATianmenGrayboxTruck* Truck = Cast<ATianmenGrayboxTruck>(GetPawn()))
    {
        Truck->CancelKeyboardControls();
    }
}

void ATianmenGrayboxTruck::SetKeyboardControl(TianmenDrive::KeyboardKey Key, bool bDown, double EventSeconds)
{
    ControlKeys.SetKey(Key, bDown, EventSeconds);
}

void ATianmenGrayboxTruck::CancelKeyboardControls()
{
    ControlKeys.CancelHeldControls();
}
