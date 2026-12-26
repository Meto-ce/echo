#include "scene.h"
#include <cmath>
#include <algorithm>

namespace echo {

const std::string Scene::kEmpty;

namespace {

Align parseAlign(const std::string& text) {
    if (text == "center") return Align::Center;
    if (text == "right") return Align::Right;
    return Align::Left;
}

// Soft shadow approximation: a few growing rounded rects with falling alpha.
void drawShadow(Graphics& g, float x, float y, float w, float h, float radius, const Color& c,
                float blur) {
    const int steps = 6;
    const float spread = std::max(1.0f, blur) / steps;
    for (int i = steps; i >= 1; --i) {
        const float grow = spread * float(i);
        Color layer = c;
        layer.a = c.a * (0.04f + 0.05f * float(steps - i) / float(steps));
        g.fill(box(x - grow, y - grow + blur * 0.25f, w + grow * 2, h + grow * 2),
               layer, radius + grow);
    }
}

}  // namespace

bool Scene::update(const std::string& line, std::string* error) {
    Json parsed;
    std::string parseError;
    if (!Json::parse(line, parsed, &parseError)) {
        error_ = "bad JSON: " + parseError;
        if (error) *error = error_;
        return false;
    }
    if (!parsed.isObject()) {
        error_ = "frame is not an object";
        if (error) *error = error_;
        return false;
    }
    root_ = std::move(parsed);
    hits_.clear();
    shapes_.clear();
    hasShape_ = false;
    ops_ = 0;

    const Json& ops = root_["ops"];
    if (ops.isArray()) ops_ = ops.size();

    const Json& hits = root_["hits"];
    if (hits.isArray()) {
        for (const Json& entry : hits.items()) {
            if (!entry.isArray() || entry.size() < 5) continue;
            HitRegion region;
            region.id = entry.at(0).str();
            region.rect = box(entry.at(1).asFloat(), entry.at(2).asFloat(), entry.at(3).asFloat(),
                              entry.at(4).asFloat());
            hits_.push_back(std::move(region));
        }
    }
    const Json& shape = root_["shape"];
    if (shape.isArray() && shape.size() >= 4) {
        shape_ = box(shape.at(0).asFloat(), shape.at(1).asFloat(), shape.at(2).asFloat(),
                     shape.at(3).asFloat());
        hasShape_ = true;
    }
    const Json& shapes = root_["shapes"];
    if (shapes.isArray()) {
        for (const Json& entry : shapes.items()) {
            if (!entry.isArray() || entry.size() < 4) continue;
            shapes_.push_back(box(entry.at(0).asFloat(), entry.at(1).asFloat(),
                                  entry.at(2).asFloat(), entry.at(3).asFloat()));
        }
    }
    error_.clear();
    return true;
}

bool Scene::inShape(float x, float y) const {
    if (shapes_.empty()) return hasShape_ && contains(shape_, x, y);
    for (const auto& rect : shapes_)
        if (contains(rect, x, y)) return true;
    return false;
}

bool Scene::bounds(D2D1_RECT_F* out) const {
    if (!out) return false;
    if (shapes_.empty()) {
        if (!hasShape_) return false;
        *out = shape_;
        return true;
    }
    D2D1_RECT_F u = shapes_.front();
    for (const auto& rect : shapes_) {
        u.left = std::min(u.left, rect.left);
        u.top = std::min(u.top, rect.top);
        u.right = std::max(u.right, rect.right);
        u.bottom = std::max(u.bottom, rect.bottom);
    }
    *out = u;
    return true;
}

const std::string& Scene::hitAt(float x, float y) const {
    for (auto it = hits_.rbegin(); it != hits_.rend(); ++it)
        if (contains(it->rect, x, y)) return it->id;
    return kEmpty;
}

void Scene::draw(Graphics& g) const { drawOps(g, root_["ops"]); }

void Scene::drawOps(Graphics& g, const Json& ops) const {
    if (!ops.isArray()) return;
    for (const Json& op : ops.items()) {
        if (!op.isArray() || op.size() < 1) continue;
        const std::string kind = op.at(0).str();
        auto f = [&](std::size_t i) { return op.at(i).asFloat(); };
        auto col = [&](std::size_t i) { return parseColor(op.at(i).str(), {1, 1, 1, 1}); };

        if (kind == "rect") {
            g.fill(box(f(1), f(2), f(3), f(4)), col(5));
        } else if (kind == "rrect") {
            g.fill(box(f(1), f(2), f(3), f(4)), col(6), f(5));
        } else if (kind == "srect") {
            g.stroke(box(f(1), f(2), f(3), f(4)), col(6), f(5), op.size() > 7 ? f(7) : 1.0f);
        } else if (kind == "circle") {
            g.circle(f(1), f(2), f(3), col(4));
        } else if (kind == "ring") {
            g.ring(f(1), f(2), f(3), col(4), op.size() > 5 ? f(5) : 1.0f);
        } else if (kind == "line") {
            g.line(f(1), f(2), f(3), f(4), col(5), op.size() > 6 ? f(6) : 1.0f);
        } else if (kind == "grad") {
            g.gradient(box(f(1), f(2), f(3), f(4)), col(6), col(7), f(5),
                       op.size() > 8 ? f(8) : 90.0f);
        } else if (kind == "tri") {
            g.triangle(f(1), f(2), f(3), f(4), f(5), f(6), col(7));
        } else if (kind == "notch") {
            g.notchBody(box(f(1), f(2), f(3), f(4)), f(6), f(5), col(7));
        } else if (kind == "shadow") {
            drawShadow(g, f(1), f(2), f(3), f(4), f(5), col(6), op.size() > 7 ? f(7) : 12.0f);
        } else if (kind == "text") {
            const std::wstring text = Graphics::widen(op.at(1).str());
            const D2D1_RECT_F r = box(f(2), f(3), f(4), f(5));
            const float size = f(6);
            const Color color = col(7);
            const Align align = op.size() > 8 ? parseAlign(op.at(8).str()) : Align::Left;
            const bool bold = op.size() > 9 && op.at(9).asBool();
            const bool wrap = op.size() > 10 && op.at(10).asBool();
            g.text(text, r, size, color, align, bold, wrap);
        } else if (kind == "field") {
            const std::wstring value = Graphics::widen(op.at(7).str());
            const std::wstring placeholder = op.size() > 13 ? Graphics::widen(op.at(13).str())
                                                            : std::wstring();
            // 9 background, 10 border, 11 text, 12 placeholder colour, 13 placeholder.
            g.field(box(f(1), f(2), f(3), f(4)), f(5), f(6), value,
                    op.size() > 8 ? op.at(8).asInt() : -1,
                    col(9), col(10), col(11), col(12), placeholder);
        } else if (kind == "image") {
            g.image(Graphics::widen(op.at(1).str()), box(f(2), f(3), f(4), f(5)), f(6),
                    op.size() > 7 ? f(7) : 1.0f);
        } else if (kind == "clip") {
            g.pushClip(box(f(1), f(2), f(3), f(4)));
        } else if (kind == "clipoff") {
            g.popClip();
        }
    }
}

}  // namespace echo
