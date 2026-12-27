// Direct2D / DirectWrite drawing layer. All coordinates are logical (96 DPI) pixels.
#pragma once
#include <windows.h>
#include <d2d1.h>
#include <dwrite.h>
#include <wincodec.h>
#include <wrl/client.h>
#include <map>
#include <string>
#include <vector>

namespace echo {

using Microsoft::WRL::ComPtr;

struct Color {
    float r{}, g{}, b{}, a{1.0f};
};

// Parses "#RRGGBB", "#RRGGBBAA", "#RGB" or a named token such as "ink".
Color parseColor(const std::string& text, Color fallback = {1, 1, 1, 1});
D2D1_COLOR_F toD2D(const Color& c);

inline D2D1_RECT_F box(float x, float y, float w, float h) { return {x, y, x + w, y + h}; }
inline bool contains(const D2D1_RECT_F& r, float x, float y) {
    return x >= r.left && x < r.right && y >= r.top && y < r.bottom;
}

enum class Align { Left, Center, Right };

class Graphics {
public:
    bool init();
    void dropBrush() { brush_.Reset(); }  // brushes belong to one render target
    ID2D1Factory* factory() const { return d2d_.Get(); }
    IDWriteFactory* dwrite() const { return dwrite_.Get(); }
    const std::wstring& font() const { return font_; }

    // Valid between Surface::begin() and Surface::end().
    ID2D1RenderTarget* rt{};

    void fill(const D2D1_RECT_F& r, const Color& c, float radius = 0);
    void stroke(const D2D1_RECT_F& r, const Color& c, float radius, float width = 1);
    void circle(float x, float y, float radius, const Color& c);
    void ring(float x, float y, float radius, const Color& c, float width);
    void line(float x1, float y1, float x2, float y2, const Color& c, float width);
    void gradient(const D2D1_RECT_F& r, const Color& from, const Color& to, float radius, float angle);
    void triangle(float x1, float y1, float x2, float y2, float x3, float y3, const Color& c);
    void polygon(const std::vector<D2D1_POINT_2F>& points, const Color& c, float strokeWidth);
    // Notch body: square top edge, optional flare into the screen edge, rounded bottom corners.
    void notchBody(const D2D1_RECT_F& r, float ear, float radius, const Color& c);
    // The notch body or a floating card. ear > 0 gives a flat top that flares
    // into the screen edge; smooth gives continuous-curvature corners.
    void shape(const D2D1_RECT_F& r, float topRadius, float bottomRadius, float ear, bool smooth,
               const Color& fill, const Color* fillBottom, const Color& border, float borderWidth);
    // Vector icon: absolute M/L/C/Q/Z data, placed at (x, y) and scaled.
    // width > 0 strokes with round caps (in icon units), otherwise it fills.
    void path(const std::string& data, float x, float y, float scale, const Color& c, float width);
    void text(const std::wstring& s, const D2D1_RECT_F& r, float size, const Color& c,
              Align align = Align::Left, bool bold = false, bool wrap = false);
    // A text field drawn by the renderer itself: the caret has to sit on a
    // glyph boundary, which only DirectWrite can work out - for Arabic, for
    // ligatures, at any DPI. `caret` is a UTF-16 index, negative for hidden.
    void field(const D2D1_RECT_F& r, float radius, float size, const std::wstring& value,
               int caret, const Color& bg, const Color& border, const Color& textColor,
               const Color& mutedColor, const std::wstring& placeholder);
    // A picture file, cropped to fill `r` with rounded corners. Missing or broken
    // files draw nothing, so whatever is underneath stays visible.
    void image(const std::wstring& path, const D2D1_RECT_F& r, float radius, float alpha);
    void dropImages() { images_.clear(); }
    void pushClip(const D2D1_RECT_F& r);
    void popClip();

    static std::wstring widen(const std::string& utf8);

    // The family DirectWrite settled on: Python measures text with it so a
    // caret lands where the glyphs actually end.
    const std::wstring& fontName() const { return font_; }

private:
    ID2D1SolidColorBrush* brush(const Color& c);
    IDWriteTextFormat* format(float size, bool bold, bool wrap);
    ComPtr<ID2D1PathGeometry> buildShape(const D2D1_RECT_F& r, float topRadius, float bottomRadius,
                                         float ear, bool smooth, bool openTop);
    std::map<std::string, ComPtr<ID2D1PathGeometry>> paths_;  // parsed once per icon
    ComPtr<ID2D1StrokeStyle> round_;
    ComPtr<ID2D1Factory> d2d_;
    ComPtr<IDWriteFactory> dwrite_;
    ComPtr<IWICImagingFactory> wic_;
    std::map<std::wstring, ComPtr<ID2D1Bitmap>> images_;
    std::map<std::pair<int, int>, ComPtr<IDWriteTextFormat>> formats_;
    ComPtr<ID2D1SolidColorBrush> brush_;
    ID2D1RenderTarget* brushOwner_{};
    std::wstring font_{L"Segoe UI"};
};

// Off-screen 32-bit premultiplied surface for the layered notch window.
class Surface {
public:
    ~Surface() { release(); }
    bool resize(Graphics& g, int width, int height, float scale);
    void begin(Graphics& g);
    bool end(Graphics& g);
    HDC dc() const { return dc_; }
    int width() const { return width_; }
    int height() const { return height_; }
    const void* pixels() const { return bits_; }

private:
    float scale_{1};
    void release();
    Graphics* graphics_{};
    HDC dc_{};
    HBITMAP bitmap_{};
    HGDIOBJ previous_{};
    void* bits_{};
    int width_{}, height_{};
    ComPtr<ID2D1DCRenderTarget> target_;
};

}  // namespace echo
