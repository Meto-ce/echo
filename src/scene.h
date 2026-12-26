// A frame sent by the Python side: a flat list of draw operations plus click regions.
#pragma once
#include <string>
#include <vector>
#include "gfx.h"
#include "json.h"

namespace echo {

struct HitRegion {
    std::string id;
    D2D1_RECT_F rect{};
};

class Scene {
public:
    // Replaces the current frame. Returns false (and keeps the old frame) on bad JSON.
    bool update(const std::string& line, std::string* error = nullptr);
    void draw(Graphics& g) const;
    void drawOps(Graphics& g, const Json& ops) const;

    const std::vector<HitRegion>& hits() const { return hits_; }
    const std::string& hitAt(float x, float y) const;
    // Region of the window that should receive the mouse; everything else passes through.
    const D2D1_RECT_F& shape() const { return shape_; }
    bool hasShape() const { return hasShape_; }
    // True inside any island of the window: the notch, a round badge beside it,
    // or the settings window that floats under it.
    bool inShape(float x, float y) const;
    // Union of every island, so the host can tell the desktop only the part of
    // the window that actually changed.
    bool bounds(D2D1_RECT_F* out) const;
    std::size_t opCount() const { return ops_; }
    const std::string& error() const { return error_; }

private:
    Json root_;
    std::vector<HitRegion> hits_;
    D2D1_RECT_F shape_{};
    std::vector<D2D1_RECT_F> shapes_;
    bool hasShape_{};
    std::size_t ops_{};
    std::string error_;
    static const std::string kEmpty;
};

}  // namespace echo
