// Frame-rate independent spring. No Windows dependencies, so it is unit tested directly.
#pragma once
#include <algorithm>
#include <cmath>

namespace echo {

struct Spring {
    float value{}, target{}, velocity{};

    void snap(float v) { value = target = v; velocity = 0; }

    // response: seconds for one oscillation period. damping: 1 = no overshoot.
    void step(float dt, float response, float damping) {
        const float omega = 6.2831853f / std::max(response, 0.05f);
        dt = std::clamp(dt, 0.0f, 0.1f);  // survive sleep, debugger pauses, etc.
        while (dt > 0.0f) {
            const float h = std::min(dt, 1.0f / 240.0f);
            velocity += (omega * omega * (target - value) - 2.0f * damping * omega * velocity) * h;
            value += velocity * h;
            dt -= h;
        }
        if (settled()) snap(target);
    }

    bool settled() const {
        return std::fabs(target - value) < 0.05f && std::fabs(velocity) < 0.5f;
    }
};

}  // namespace echo
