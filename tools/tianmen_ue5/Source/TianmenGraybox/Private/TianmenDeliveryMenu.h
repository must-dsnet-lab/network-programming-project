#pragma once

#include "CoreMinimal.h"

struct FTianmenDeliveryFrame;

// Pause is an input state, not UWorld pause. Heartbeats and authoritative
// snapshots must continue to flow in both local windows and on the LAN.
struct FTianmenDeliveryMenu
{
    enum class EPage { Hidden, Main, Keys, Room, Settings, Restart, Leave, Recovery };
    enum class EChoice { None, Resume, Restart, Leave, Apply, RecoverLink };
    EPage Page = EPage::Hidden;
    int32 Selected = 0;
    bool bDual = false;
    bool bOnline = false;
    bool bPeerMenu = false;
    bool bFromRecovery = false;
    FVector2D LastMouse = {-1, -1};
    // Settings are local to this delivery window. Only the launcher persists defaults.
    int32 Quality = 3;
    int32 Volume = 100;
    int32 DraftQuality = 3;
    int32 DraftVolume = 100;

    bool IsOpen() const { return Page != EPage::Hidden; }
    bool IsConfirmation() const { return Page == EPage::Restart || Page == EPage::Leave; }
    int32 Count() const
    {
        if (!IsOpen()) { return 0; }
        if (Page == EPage::Main) { return 5; }
        if (Page == EPage::Settings) { return 7; }
        return IsConfirmation() || Page == EPage::Recovery ? 2 : 1;
    }

    bool CanOfferRecovery(const FTianmenDeliveryFrame& Frame) const;
    void Show(EPage Next);
    void Back();
    void Move(int32 Step, bool bHorizontal = false);
    void Hover(FVector2D Size, FVector2D Mouse);
    EChoice Activate();

    // One coordinate space for both painting and hit testing, including split windows.
    struct FPanel { double X, Y, Scale; };
    struct FButton { double X, Y, W, H; };
    static constexpr double Column = 424;
    static constexpr double Right = 444;
    static constexpr double Width = Right + Column;
    static FPanel Layout(FVector2D Size);
    FButton Button(int32 Index) const;
    int32 Hit(FVector2D Size, FVector2D Mouse) const;

    using FLabel = TFunctionRef<void(const FString&, double, double, double, double, FLinearColor, bool)>;
    using FRect = TFunctionRef<void(double, double, double, double, FLinearColor)>;
    void Draw(FVector2D Size, const FTianmenDeliveryFrame& Frame, bool bChinese, FLabel Label, FRect Rect) const;
};
