#include "TianmenDeliveryFeedback.h"
#include "TianmenDeliveryLink.h"

bool FTianmenDeliveryFeedback::Update(const FTianmenDeliveryFrame& Frame, double Now, bool bAudioReady)
{
    const bool bLoss = Frame.LinkLost();
    const bool bFirstLoss = bLoss && LossAt < 0.0;
    if (bFirstLoss)
    {
        LossAt = Now;
        bTonePending = true;
    }
    // A single late packet can briefly enter retrying without a confirmed disconnect.
    const bool bConfirmed = Frame.Status != TEXT("retrying") || Now - LossAt >= 0.15;
    const bool bPlayTone = bLoss && bTonePending && bAudioReady && bConfirmed;
    if (bPlayTone) { bTonePending = false; }
    SignalStep = bLoss && Now - LossAt < 1.2 ? 1 + int32((Now - LossAt) * 15.0) : 0;
    const auto& Car = Frame.Player();
    if (Frame.bDone)
    {
        Notice = Frame.bSuccess ? EDriveNotice::Finished : EDriveNotice::Failed;
    }
    else if (Frame.InputBlocked())
    {
        Notice = EDriveNotice::None;
    }
    else
    {
        EDriveNotice Event = EDriveNotice::None;
        if (LossAt >= 0.0) { Event = EDriveNotice::Online; }
        else if (bWasLive)
        {
            if (Car.Collisions > LastCollisions) { Event = EDriveNotice::Impact; }
            else if (!bServiced && Car.bServiced) { Event = Frame.bPlayerB ? EDriveNotice::Loaded : EDriveNotice::Unloaded; }
            else if (Peer != Frame.Peer)
            {
                if (Frame.Peer == TEXT("offline")) { Event = EDriveNotice::PeerLost; }
                else if (Frame.Peer == TEXT("protected")) { Event = EDriveNotice::PeerProtected; }
                else if (Frame.Peer == TEXT("left")) { Event = EDriveNotice::PeerLeft; }
                else if (Frame.Peer == TEXT("ai")) { Event = EDriveNotice::AI; }
            }
        }
        if (Event != EDriveNotice::None)
        {
            Notice = Event;
            Until = Now + 1.8;
        }
        else if (Now >= Until || (Peer != Frame.Peer &&
            (Notice == EDriveNotice::PeerLost || Notice == EDriveNotice::PeerProtected ||
             Notice == EDriveNotice::PeerLeft || Notice == EDriveNotice::AI)))
        {
            Notice = EDriveNotice::None;
        }
    }
    // A lobby wait is a successful return. A brief authority handoff ("paused")
    // can still be part of the same retry and must not re-arm the alert.
    if (!Frame.InputBlocked() || Frame.bDone || Frame.Status == TEXT("waiting"))
    {
        LossAt = -1.0;
        bTonePending = false;
    }
    LastCollisions = Car.Collisions;
    bServiced = Car.bServiced;
    bWasLive = !Frame.InputBlocked();
    Peer = Frame.Peer;
    return bPlayTone;
}
