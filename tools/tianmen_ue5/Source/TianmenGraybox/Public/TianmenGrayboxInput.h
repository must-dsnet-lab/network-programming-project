#pragma once

#include <algorithm>
#include <cmath>
#include <cstddef>

namespace TianmenDrive
{
struct Input
{
    double Throttle;
    double Steering;
    bool Braking;
    bool Parked;
    double ForwardLimitKmh = 48.0;
};

enum class KeyboardKey { SteerLeft, SteerRight, HoldSteering, LeftShift, RightShift, Count };

// Real event time preserves taps between frames. The vehicle still moves in fixed simulation steps.
class KeyboardControls
{
public:
    void SetKey(KeyboardKey Key, bool Pressed, double NowSeconds)
    {
        AdvanceClock(NowSeconds);
        const bool WasShifting = ShiftHeld();
        Keys[static_cast<std::size_t>(Key)] = Pressed;
        const bool IsShifting = ShiftHeld();
        if (!WasShifting && IsShifting)
        {
            ShiftWasReduced = false;
            NextShiftReduction = ClockSeconds + 0.50;
        }
        else if (WasShifting && !IsShifting && !ShiftWasReduced)
        {
            SpeedBand = std::min(SpeedBand + 1, LastSpeedBand);
        }
    }

    void AdvanceClock(double NowSeconds)
    {
        if (!ClockReady)
        {
            ClockSeconds = NowSeconds;
            ClockReady = true;
        }
        const double EventSeconds = std::max(ClockSeconds, NowSeconds);
        const bool Left = IsHeld(KeyboardKey::SteerLeft);
        const bool Right = IsHeld(KeyboardKey::SteerRight);
        if (Left != Right)
        {
            const double Change = (Right ? 0.50 : -0.50) * (EventSeconds - ClockSeconds);
            Steering = std::clamp(Steering + Change, -1.0, 1.0);
        }
        ClockSeconds = EventSeconds;
        if (ShiftHeld() && ClockSeconds + 1e-9 >= NextShiftReduction)
        {
            ShiftWasReduced = true;
            while (SpeedBand > 0 && ClockSeconds + 1e-9 >= NextShiftReduction)
            {
                --SpeedBand;
                NextShiftReduction += 0.30;
            }
        }
    }

    void StepSteering(double DeltaSeconds)
    {
        if (IsHeld(KeyboardKey::HoldSteering)
            || (IsHeld(KeyboardKey::SteerLeft) != IsHeld(KeyboardKey::SteerRight)))
        {
            return;
        }
        const double Angle = std::abs(Steering);
        const double ReturnRate = std::clamp(Angle * 3.4, 0.27, 1.25);
        Steering = std::copysign(std::max(0.0, Angle - ReturnRate * DeltaSeconds), Steering);
    }

    void CancelHeldControls()
    {
        std::fill_n(Keys, static_cast<std::size_t>(KeyboardKey::Count), false);
        ClockReady = false;
        ShiftWasReduced = false;
        NextShiftReduction = 0.0;
    }

    Input MakeInput(bool Forward, bool Reverse, bool Brake, bool Parked) const
    {
        const bool Braking = Brake || (Forward && Reverse);
        const double Direction = Braking || SpeedBand == 0 ? 0.0 : double(Forward) - double(Reverse);
        return {Direction, Steering, Braking, Parked, double(GetSpeedLimitKmh())};
    }

    int GetSpeedLimitKmh() const { return SpeedBands[SpeedBand]; }
    double GetSteering() const { return Steering; }
    bool IsHoldingSteering() const { return IsHeld(KeyboardKey::HoldSteering); }

private:
    static constexpr int SpeedBands[] = {0, 6, 14, 24, 36, 48};
    static constexpr int LastSpeedBand = sizeof(SpeedBands) / sizeof(SpeedBands[0]) - 1;

    bool IsHeld(KeyboardKey Key) const { return Keys[static_cast<std::size_t>(Key)]; }
    bool ShiftHeld() const { return IsHeld(KeyboardKey::LeftShift) || IsHeld(KeyboardKey::RightShift); }

    bool Keys[static_cast<std::size_t>(KeyboardKey::Count)] = {};
    double ClockSeconds = 0.0;
    double NextShiftReduction = 0.0;
    double Steering = 0.0;
    int SpeedBand = 0;
    bool ClockReady = false;
    bool ShiftWasReduced = false;
};
}
