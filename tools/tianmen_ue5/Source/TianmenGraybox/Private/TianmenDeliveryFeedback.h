#pragma once

#include "CoreMinimal.h"

struct FTianmenDeliveryFrame;

enum class EDriveNotice : uint8
{
    None, Online, Impact, Loaded, Unloaded, PeerLost, PeerProtected, PeerLeft, AI, Finished, Failed, Leaving
};

// Driven by the local clock, including while the authoritative trip clock is frozen.
struct FTianmenDeliveryFeedback
{
    EDriveNotice Notice = EDriveNotice::None;
    int32 SignalStep = 0;

    // Defer the one-shot tone while Windows' network panel has muted the game.
    bool Update(const FTianmenDeliveryFrame& Frame, double Now, bool bAudioReady = true);

private:
    double LossAt = -1.0;
    bool bTonePending = false;
    double Until = 0.0;
    int32 LastCollisions = 0;
    bool bWasLive = false;
    bool bServiced = false;
    FString Peer;
};

struct FTianmenPedalGuard
{
    bool Allow(bool bLive, bool bPressed)
    {
        if (!bLive) { bNeedRelease = true; }
        else if (!bPressed) { bNeedRelease = false; }
        return !bNeedRelease;
    }

private:
    bool bNeedRelease = true;
};
