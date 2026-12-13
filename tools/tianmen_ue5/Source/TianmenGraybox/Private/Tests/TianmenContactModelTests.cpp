#if defined(TIANMEN_CONTACT_STANDALONE_TEST)

#include "../TianmenContactModel.h"

#include <cassert>
#include <cmath>

int main()
{
    using namespace TianmenContact;

    assert(ImpactStrengthFromSpeed(-120.0) == 0.0);
    assert(ImpactStrengthFromSpeed(12.0) == 0.0);
    assert(ImpactStrengthFromSpeed(30.0) > 0.0);
    assert(ImpactStrengthFromSpeed(100.0) < ImpactStrengthFromSpeed(380.0));
    assert(ImpactStrengthFromSpeed(900.0) == 1.0);
    assert(TangentialSpeedFraction(0.10) > TangentialSpeedFraction(0.75));
    assert(TangentialSpeedFraction(1.0) == 0.0);
    assert(ReboundSpeed(900.0) <= 95.0);

    assert(PitchOnSingleAxle(3.0, false, true, 1.0 / 120.0) < 3.0);
    assert(PitchOnSingleAxle(-4.0, true, false, 1.0 / 120.0) > -4.0);
    assert(PitchOnSingleAxle(2.0, true, true, 0.5) == 2.0);
    assert(PitchOnSingleAxle(-2.0, false, false, 0.5) == -2.0);
    assert(PitchOnSingleAxle(2.0, false, true, 10.0) == -24.0);

    assert(IsSupportingContact(true, 1.0));
    assert(IsSupportingContact(true, 0.45));
    assert(!IsSupportingContact(true, 0.32));
    assert(!IsSupportingContact(false, 1.0));
    assert(!IsSupportingContact(true, -1.0));
    assert(ShouldSettleOnSlope(7.0, 90.0));
    assert(!ShouldSettleOnSlope(7.0, 350.0));
    assert(!ShouldSettleOnSlope(80.0, 90.0));

    constexpr double StepSeconds = 1.0 / 120.0;
    double Height = 5'000.0;
    double Velocity = 0.0;
    for (int I = 0; I < 120; ++I)
    {
        Height += VerticalDistance(Velocity, StepSeconds);
        Velocity -= GravityCmPerSecondSquared * StepSeconds;
    }
    assert(std::abs(Height - 4'510.0) < 1e-9);
    assert(std::abs(Velocity + GravityCmPerSecondSquared) < 1e-9);
}

#endif
