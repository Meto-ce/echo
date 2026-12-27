#include "gfx.h"
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <map>

namespace echo {
namespace {

const std::map<std::string, Color>& palette() {
    static const std::map<std::string, Color> kPalette = {
        {"transparent", {0, 0, 0, 0}}, {"white", {1, 1, 1, 1}}, {"black", {0, 0, 0, 1}},
    };
    return kPalette;
}

int hexDigit(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

}  // namespace

Color parseColor(const std::string& text, Color fallback) {
    if (text.empty()) return fallback;
    if (text[0] != '#') {
        auto it = palette().find(text);
        return it == palette().end() ? fallback : it->second;
    }
    const std::string hex = text.substr(1);
    auto byte = [&](std::size_t i) { return float(hexDigit(hex[i]) * 16 + hexDigit(hex[i + 1])) / 255.0f; };
    if (hex.size() >= 6) {
        Color c{byte(0), byte(2), byte(4), 1.0f};
        if (hex.size() >= 8) c.a = byte(6);
        return c;
    }
    if (hex.size() == 3) {
        auto nib = [&](std::size_t i) { return float(hexDigit(hex[i]) * 17) / 255.0f; };
        return {nib(0), nib(1), nib(2), 1.0f};
    }
    return fallback;
}

D2D1_COLOR_F toD2D(const Color& c) { return D2D1::ColorF(c.r, c.g, c.b, c.a); }

std::wstring Graphics::widen(const std::string& utf8) {
    if (utf8.empty()) return {};
    const int size = MultiByteToWideChar(CP_UTF8, 0, utf8.c_str(), int(utf8.size()), nullptr, 0);
    if (size <= 0) return {};
    std::wstring out(std::size_t(size), L'\0');
    MultiByteToWideChar(CP_UTF8, 0, utf8.c_str(), int(utf8.size()), out.data(), size);
    return out;
}

bool Graphics::init() {
    if (FAILED(D2D1CreateFactory(D2D1_FACTORY_TYPE_SINGLE_THREADED, __uuidof(ID2D1Factory), nullptr,
                                 reinterpret_cast<void**>(d2d_.GetAddressOf()))))
        return false;
    if (FAILED(DWriteCreateFactory(DWRITE_FACTORY_TYPE_SHARED, __uuidof(IDWriteFactory),
                                   reinterpret_cast<IUnknown**>(dwrite_.GetAddressOf()))))
        return false;
    ComPtr<IDWriteFontCollection> fonts;
    if (SUCCEEDED(dwrite_->GetSystemFontCollection(&fonts, FALSE))) {
        for (const wchar_t* name : {L"Segoe UI Variable Text", L"Segoe UI", L"Inter", L"Arial",
                                    L"Tahoma", L"Liberation Sans", L"DejaVu Sans"}) {
            UINT32 index = 0;
            BOOL exists = FALSE;
            if (SUCCEEDED(fonts->FindFamilyName(name, &index, &exists)) && exists) {
                font_ = name;
                break;
            }
        }
    }
    return true;
}

ID2D1SolidColorBrush* Graphics::brush(const Color& c) {
    if (!brush_ || brushOwner_ != rt) {
        brush_.Reset();
        rt->CreateSolidColorBrush(toD2D(c), &brush_);
        brushOwner_ = rt;
    }
    brush_->SetColor(toD2D(c));
    return brush_.Get();
}

void Graphics::fill(const D2D1_RECT_F& r, const Color& c, float radius) {
    if (c.a <= 0.0f) return;
    if (radius <= 0.0f) {
        rt->FillRectangle(r, brush(c));
        return;
    }
    rt->FillRoundedRectangle(D2D1::RoundedRect(r, radius, radius), brush(c));
}

void Graphics::stroke(const D2D1_RECT_F& r, const Color& c, float radius, float width) {
    if (c.a <= 0.0f) return;
    rt->DrawRoundedRectangle(D2D1::RoundedRect(r, radius, radius), brush(c), width);
}

void Graphics::circle(float x, float y, float radius, const Color& c) {
    if (c.a <= 0.0f) return;
    rt->FillEllipse(D2D1::Ellipse(D2D1::Point2F(x, y), radius, radius), brush(c));
}

void Graphics::ring(float x, float y, float radius, const Color& c, float width) {
    if (c.a <= 0.0f) return;
    rt->DrawEllipse(D2D1::Ellipse(D2D1::Point2F(x, y), radius, radius), brush(c), width);
}

void Graphics::line(float x1, float y1, float x2, float y2, const Color& c, float width) {
    if (c.a <= 0.0f) return;
    rt->DrawLine(D2D1::Point2F(x1, y1), D2D1::Point2F(x2, y2), brush(c), width);
}

void Graphics::gradient(const D2D1_RECT_F& r, const Color& from, const Color& to, float radius,
                        float angle) {
    const D2D1_GRADIENT_STOP stops[] = {{0.0f, toD2D(from)}, {1.0f, toD2D(to)}};
    ComPtr<ID2D1GradientStopCollection> collection;
    ComPtr<ID2D1LinearGradientBrush> b;
    if (FAILED(rt->CreateGradientStopCollection(stops, 2, &collection))) return;
    const float radians = angle * 3.14159265f / 180.0f;
    const float cx = (r.left + r.right) * 0.5f, cy = (r.top + r.bottom) * 0.5f;
    const float dx = std::cos(radians) * 0.5f, dy = std::sin(radians) * 0.5f;
    const D2D1_POINT_2F p1{cx - dx * (r.right - r.left), cy - dy * (r.bottom - r.top)};
    const D2D1_POINT_2F p2{cx + dx * (r.right - r.left), cy + dy * (r.bottom - r.top)};
    if (FAILED(rt->CreateLinearGradientBrush(D2D1::LinearGradientBrushProperties(p1, p2),
                                             collection.Get(), &b)))
        return;
    if (radius <= 0.0f) rt->FillRectangle(r, b.Get());
    else rt->FillRoundedRectangle(D2D1::RoundedRect(r, radius, radius), b.Get());
}

void Graphics::triangle(float x1, float y1, float x2, float y2, float x3, float y3, const Color& c) {
    polygon({{x1, y1}, {x2, y2}, {x3, y3}}, c, 0);
}

void Graphics::polygon(const std::vector<D2D1_POINT_2F>& points, const Color& c, float strokeWidth) {
    if (points.size() < 2 || c.a <= 0.0f) return;
    ComPtr<ID2D1PathGeometry> path;
    ComPtr<ID2D1GeometrySink> sink;
    if (FAILED(d2d_->CreatePathGeometry(&path)) || FAILED(path->Open(&sink))) return;
    sink->BeginFigure(points.front(), strokeWidth > 0 ? D2D1_FIGURE_BEGIN_HOLLOW
                                                      : D2D1_FIGURE_BEGIN_FILLED);
    for (std::size_t i = 1; i < points.size(); ++i) sink->AddLine(points[i]);
    sink->EndFigure(strokeWidth > 0 ? D2D1_FIGURE_END_OPEN : D2D1_FIGURE_END_CLOSED);
    sink->Close();
    if (strokeWidth > 0) rt->DrawGeometry(path.Get(), brush(c), strokeWidth);
    else rt->FillGeometry(path.Get(), brush(c));
}

void Graphics::notchBody(const D2D1_RECT_F& r, float ear, float radius, const Color& c) {
    if (c.a <= 0.0f) return;
    ComPtr<ID2D1PathGeometry> path;
    ComPtr<ID2D1GeometrySink> sink;
    if (FAILED(d2d_->CreatePathGeometry(&path)) || FAILED(path->Open(&sink))) return;
    D2D1_POINT_2F at{r.left - ear, r.top};
    auto lineTo = [&](float x, float y) {
        at = {x, y};
        sink->AddLine(at);
    };
    auto curve = [&](float cornerX, float cornerY, float x, float y) {
        constexpr float k = 0.5523f;
        sink->AddBezier(D2D1::BezierSegment({at.x + (cornerX - at.x) * k, at.y + (cornerY - at.y) * k},
                                            {x + (cornerX - x) * k, y + (cornerY - y) * k}, {x, y}));
        at = {x, y};
    };
    const float rad = std::max(0.0f, std::min({radius, (r.right - r.left) * 0.5f, (r.bottom - r.top) * 0.5f}));
    sink->BeginFigure(at, D2D1_FIGURE_BEGIN_FILLED);
    if (ear > 0.0f) curve(r.left, r.top, r.left, r.top + ear);
    else lineTo(r.left, r.top);
    lineTo(r.left, r.bottom - rad);
    curve(r.left, r.bottom, r.left + rad, r.bottom);
    lineTo(r.right - rad, r.bottom);
    curve(r.right, r.bottom, r.right, r.bottom - rad);
    lineTo(r.right, r.top + ear);
    if (ear > 0.0f) curve(r.right, r.top, r.right + ear, r.top);
    else lineTo(r.right, r.top);
    sink->EndFigure(D2D1_FIGURE_END_CLOSED);
    sink->Close();
    rt->FillGeometry(path.Get(), brush(c));
}

ComPtr<ID2D1PathGeometry> Graphics::buildShape(const D2D1_RECT_F& r, float topRadius,
                                               float bottomRadius, float ear, bool smooth,
                                               bool openTop) {
    ComPtr<ID2D1PathGeometry> path;
    ComPtr<ID2D1GeometrySink> sink;
    if (FAILED(d2d_->CreatePathGeometry(&path)) || FAILED(path->Open(&sink))) return nullptr;
    const float w = r.right - r.left, h = r.bottom - r.top;
    // A continuous corner starts its bend earlier than a circular one, so the
    // edge has no visible point where the straight line turns into an arc.
    const float reach = smooth ? 1.3f : 1.0f;
    const float k = smooth ? 0.70f : 0.5523f;
    const float limit = std::max(0.0f, std::min(w * 0.5f, ear > 0 ? h : h * 0.5f));
    const float bottom = std::min(std::max(0.0f, bottomRadius) * reach, limit);
    const float top = ear > 0 ? 0.0f : std::min(std::max(0.0f, topRadius) * reach, limit);
    D2D1_POINT_2F at{};
    auto lineTo = [&](float x, float y) {
        at = {x, y};
        sink->AddLine(at);
    };
    auto curve = [&](float cx, float cy, float x, float y) {
        sink->AddBezier(D2D1::BezierSegment({at.x + (cx - at.x) * k, at.y + (cy - at.y) * k},
                                            {x + (cx - x) * k, y + (cy - y) * k}, {x, y}));
        at = {x, y};
    };
    const float flare = std::max(0.0f, std::min(ear, h * 0.5f));
    at = flare > 0 ? D2D1_POINT_2F{r.left - flare, r.top} : D2D1_POINT_2F{r.left + top, r.top};
    sink->BeginFigure(at, D2D1_FIGURE_BEGIN_FILLED);
    if (flare > 0) curve(r.left, r.top, r.left, r.top + flare);
    else curve(r.left, r.top, r.left, r.top + top);
    lineTo(r.left, r.bottom - bottom);
    curve(r.left, r.bottom, r.left + bottom, r.bottom);
    lineTo(r.right - bottom, r.bottom);
    curve(r.right, r.bottom, r.right, r.bottom - bottom);
    lineTo(r.right, r.top + (flare > 0 ? flare : top));
    if (flare > 0) curve(r.right, r.top, r.right + flare, r.top);
    else curve(r.right, r.top, r.right - top, r.top);
    sink->EndFigure(openTop ? D2D1_FIGURE_END_OPEN : D2D1_FIGURE_END_CLOSED);
    if (FAILED(sink->Close())) return nullptr;
    return path;
}

void Graphics::shape(const D2D1_RECT_F& r, float topRadius, float bottomRadius, float ear,
                     bool smooth, const Color& fillColor, const Color* fillBottom,
                     const Color& border, float borderWidth) {
    ComPtr<ID2D1PathGeometry> path =
        buildShape(r, topRadius, bottomRadius, ear, smooth, false);
    if (!path) return;
    ComPtr<ID2D1LinearGradientBrush> gradientBrush;
    if (fillBottom) {
        const D2D1_GRADIENT_STOP stops[] = {{0.0f, toD2D(fillColor)}, {1.0f, toD2D(*fillBottom)}};
        ComPtr<ID2D1GradientStopCollection> collection;
        if (SUCCEEDED(rt->CreateGradientStopCollection(stops, 2, &collection)))
            rt->CreateLinearGradientBrush(
                D2D1::LinearGradientBrushProperties({r.left, r.top}, {r.left, r.bottom}),
                collection.Get(), &gradientBrush);
    }
    if (gradientBrush) rt->FillGeometry(path.Get(), gradientBrush.Get());
    else if (fillColor.a > 0) rt->FillGeometry(path.Get(), brush(fillColor));
    if (border.a > 0 && borderWidth > 0) {
        // Hanging from the screen edge there is no top side to outline.
        ComPtr<ID2D1PathGeometry> outline =
            ear > 0 || topRadius <= 0
                ? buildShape(r, topRadius, bottomRadius, ear, smooth, true)
                : path;
        if (outline) rt->DrawGeometry(outline.Get(), brush(border), borderWidth);
    }
}

void Graphics::path(const std::string& data, float x, float y, float scale, const Color& c,
                    float width) {
    if (c.a <= 0.0f || scale <= 0.0f || data.empty()) return;
    const std::string key = (width > 0 ? "s" : "f") + data;
    auto found = paths_.find(key);
    if (found == paths_.end()) {
        if (paths_.size() > 256) paths_.clear();
        ComPtr<ID2D1PathGeometry> geometry;
        ComPtr<ID2D1GeometrySink> sink;
        if (FAILED(d2d_->CreatePathGeometry(&geometry)) || FAILED(geometry->Open(&sink))) return;
        sink->SetFillMode(D2D1_FILL_MODE_ALTERNATE);
        const char* p = data.c_str();
        bool open = false;
        D2D1_POINT_2F at{};
        auto number = [&]() {
            while (*p == ' ' || *p == ',') ++p;
            char* end = nullptr;
            const float value = std::strtof(p, &end);
            if (end != p) p = end;
            return value;
        };
        auto point = [&]() {
            const float px = number();
            const float py = number();
            return D2D1_POINT_2F{px, py};
        };
        while (*p) {
            const char command = *p++;
            if (command == 'M') {
                if (open) sink->EndFigure(D2D1_FIGURE_END_OPEN);
                at = point();
                sink->BeginFigure(at, width > 0 ? D2D1_FIGURE_BEGIN_HOLLOW
                                                : D2D1_FIGURE_BEGIN_FILLED);
                open = true;
            } else if (!open) {
                continue;
            } else if (command == 'L') {
                at = point();
                sink->AddLine(at);
            } else if (command == 'C') {
                const auto a = point(), b = point(), end = point();
                sink->AddBezier(D2D1::BezierSegment(a, b, end));
                at = end;
            } else if (command == 'Q') {
                const auto a = point(), end = point();
                // The same curve written as a cubic: one code path for every bend.
                constexpr float t = 2.0f / 3.0f;
                sink->AddBezier(D2D1::BezierSegment(
                    {at.x + (a.x - at.x) * t, at.y + (a.y - at.y) * t},
                    {end.x + (a.x - end.x) * t, end.y + (a.y - end.y) * t}, end));
                at = end;
            } else if (command == 'Z') {
                sink->EndFigure(D2D1_FIGURE_END_CLOSED);
                open = false;
            }
        }
        if (open) sink->EndFigure(D2D1_FIGURE_END_OPEN);
        if (FAILED(sink->Close())) return;
        found = paths_.emplace(key, geometry).first;
    }
    if (!round_) {
        d2d_->CreateStrokeStyle(
            D2D1::StrokeStyleProperties(D2D1_CAP_STYLE_ROUND, D2D1_CAP_STYLE_ROUND,
                                        D2D1_CAP_STYLE_ROUND, D2D1_LINE_JOIN_ROUND),
            nullptr, 0, &round_);
    }
    D2D1_MATRIX_3X2_F before;
    rt->GetTransform(&before);
    rt->SetTransform(D2D1::Matrix3x2F::Scale(scale, scale) *
                     D2D1::Matrix3x2F::Translation(x, y) * before);
    if (width > 0) rt->DrawGeometry(found->second.Get(), brush(c), width, round_.Get());
    else rt->FillGeometry(found->second.Get(), brush(c));
    rt->SetTransform(before);
}

IDWriteTextFormat* Graphics::format(float size, bool bold, bool wrap) {
    // One format per size, weight and flow, fully configured once. Changing a
    // shared format on every draw cost an allocation per label per frame.
    ComPtr<IDWriteTextFormat>& entry =
        formats_[{int(std::lround(size * 4)), (bold ? 1 : 0) | (wrap ? 2 : 0)}];
    if (entry) return entry.Get();
    if (FAILED(dwrite_->CreateTextFormat(
            font_.c_str(), nullptr,
            bold ? DWRITE_FONT_WEIGHT_SEMI_BOLD : DWRITE_FONT_WEIGHT_NORMAL,
            DWRITE_FONT_STYLE_NORMAL, DWRITE_FONT_STRETCH_NORMAL, size, L"", &entry)))
        return nullptr;
    // A paragraph wraps and is allowed to run long; a label stays on one line
    // and ends in an ellipsis.
    if (wrap) {
        entry->SetWordWrapping(DWRITE_WORD_WRAPPING_WRAP);
        entry->SetParagraphAlignment(DWRITE_PARAGRAPH_ALIGNMENT_NEAR);
    } else {
        entry->SetWordWrapping(DWRITE_WORD_WRAPPING_NO_WRAP);
        entry->SetParagraphAlignment(DWRITE_PARAGRAPH_ALIGNMENT_CENTER);
        ComPtr<IDWriteInlineObject> ellipsis;
        if (SUCCEEDED(dwrite_->CreateEllipsisTrimmingSign(entry.Get(), &ellipsis))) {
            const DWRITE_TRIMMING trimming{DWRITE_TRIMMING_GRANULARITY_CHARACTER, 0, 0};
            entry->SetTrimming(&trimming, ellipsis.Get());
        }
    }
    return entry.Get();
}

void Graphics::text(const std::wstring& s, const D2D1_RECT_F& r, float size, const Color& c,
                    Align align, bool bold, bool wrap) {
    if (s.empty() || c.a <= 0.0f || size <= 0.0f) return;
    IDWriteTextFormat* f = format(size, bold, wrap);
    if (!f) return;
    f->SetTextAlignment(align == Align::Left ? DWRITE_TEXT_ALIGNMENT_LEADING
                        : align == Align::Center ? DWRITE_TEXT_ALIGNMENT_CENTER
                                                 : DWRITE_TEXT_ALIGNMENT_TRAILING);
    rt->DrawText(s.c_str(), static_cast<UINT32>(s.size()), f, r, brush(c),
                 D2D1_DRAW_TEXT_OPTIONS_CLIP);
}

void Graphics::field(const D2D1_RECT_F& r, float radius, float size, const std::wstring& value,
                     int caret, const Color& bg, const Color& border, const Color& textColor,
                     const Color& mutedColor, const std::wstring& placeholder) {
    fill(r, bg, radius);
    stroke(r, border, radius, 1.0f);

    const float pad = 9.0f;
    const float inner = r.right - r.left - pad * 2.0f;
    if (inner <= 4.0f) return;

    // Where the caret goes comes from DirectWrite's own hit test: only the
    // layout knows where a glyph boundary falls once letters join up.
    float caretX = 0.0f;
    bool haveCaret = false;
    if (!value.empty() && caret >= 0) {
        if (IDWriteTextFormat* measure = format(size, false, false)) {
            measure->SetTextAlignment(DWRITE_TEXT_ALIGNMENT_LEADING);
            ComPtr<IDWriteTextLayout> layout;
            const int clamped = caret > static_cast<int>(value.size())
                                    ? static_cast<int>(value.size()) : caret;
            if (SUCCEEDED(dwrite_->CreateTextLayout(value.c_str(),
                                                    static_cast<UINT32>(value.size()),
                                                    measure, 100000.0f, r.bottom - r.top,
                                                    &layout)) && layout) {
                FLOAT cx = 0.0f, cy = 0.0f;
                DWRITE_HIT_TEST_METRICS metrics{};
                if (SUCCEEDED(layout->HitTestTextPosition(static_cast<UINT32>(clamped), FALSE, &cx,
                                                          &cy, &metrics))) {
                    caretX = cx;
                    haveCaret = true;
                }
            }
        }
    }

    float originX = r.left + pad;
    if (haveCaret && caretX > inner - 2.0f) originX -= (caretX - (inner - 2.0f));

    // Drawn with the same call every other label uses, so the field can never
    // render text differently from the rest of the notch.
    pushClip(r);
    if (value.empty()) {
        if (!placeholder.empty())
            text(placeholder, D2D1::RectF(r.left + pad, r.top, r.right - pad, r.bottom), size,
                 mutedColor, Align::Left, false);
    } else {
        text(value, D2D1::RectF(originX, r.top, originX + 6000.0f, r.bottom), size, textColor,
             Align::Left, false);
    }
    popClip();

    if (haveCaret) {
        const float x = originX + caretX;
        fill(D2D1::RectF(x, r.top + 5.0f, x + 1.6f, r.bottom - 5.0f), textColor);
    }
}

void Graphics::image(const std::wstring& path, const D2D1_RECT_F& r, float radius, float alpha) {
    if (path.empty() || alpha <= 0.0f) return;
    auto found = images_.find(path);
    if (found == images_.end()) {
        if (images_.size() > 16) images_.clear();
        ComPtr<ID2D1Bitmap> bitmap;
        if (!wic_)
            CoCreateInstance(CLSID_WICImagingFactory, nullptr, CLSCTX_INPROC_SERVER,
                             IID_IWICImagingFactory, reinterpret_cast<void**>(wic_.GetAddressOf()));
        ComPtr<IWICBitmapDecoder> decoder;
        ComPtr<IWICBitmapFrameDecode> frame;
        ComPtr<IWICFormatConverter> converter;
        if (wic_ &&
            SUCCEEDED(wic_->CreateDecoderFromFilename(path.c_str(), nullptr, GENERIC_READ,
                                                      WICDecodeMetadataCacheOnLoad, &decoder)) &&
            SUCCEEDED(decoder->GetFrame(0, &frame)) &&
            SUCCEEDED(wic_->CreateFormatConverter(&converter)) &&
            SUCCEEDED(converter->Initialize(frame.Get(), GUID_WICPixelFormat32bppPBGRA,
                                            WICBitmapDitherTypeNone, nullptr, 0.0,
                                            WICBitmapPaletteTypeCustom)))
            rt->CreateBitmapFromWicBitmap(converter.Get(), nullptr, &bitmap);
        found = images_.emplace(path, bitmap).first;  // remember failures too
    }
    ID2D1Bitmap* bitmap = found->second.Get();
    if (!bitmap) return;
    const D2D1_SIZE_F size = bitmap->GetSize();
    const float w = r.right - r.left, h = r.bottom - r.top;
    if (size.width <= 0 || size.height <= 0 || w <= 0 || h <= 0) return;
    const float zoom = std::max(w / size.width, h / size.height);
    ComPtr<ID2D1BitmapBrush> fill;
    if (FAILED(rt->CreateBitmapBrush(bitmap, &fill))) return;
    fill->SetTransform(D2D1::Matrix3x2F::Scale(zoom, zoom) *
                       D2D1::Matrix3x2F::Translation(r.left + (w - size.width * zoom) * 0.5f,
                                                     r.top + (h - size.height * zoom) * 0.5f));
    fill->SetOpacity(alpha);
    rt->FillRoundedRectangle(D2D1::RoundedRect(r, radius, radius), fill.Get());
}

void Graphics::pushClip(const D2D1_RECT_F& r) { rt->PushAxisAlignedClip(r, D2D1_ANTIALIAS_MODE_PER_PRIMITIVE); }
void Graphics::popClip() { rt->PopAxisAlignedClip(); }

void Surface::release() {
    if (graphics_) {
        graphics_->dropImages();  // bitmaps die with their target
        graphics_->dropBrush();
    }
    target_.Reset();
    if (dc_) {
        SelectObject(dc_, previous_);
        DeleteObject(bitmap_);
        DeleteDC(dc_);
        dc_ = nullptr;
        bitmap_ = nullptr;
        bits_ = nullptr;
    }
}

bool Surface::resize(Graphics& g, int width, int height, float scale) {
    if (width == width_ && height == height_ && target_) {
        scale_ = scale;
        return true;
    }
    release();
    graphics_ = &g;
    width_ = width;
    height_ = height;
    scale_ = scale;
    BITMAPINFO info{};
    info.bmiHeader.biSize = sizeof(BITMAPINFOHEADER);
    info.bmiHeader.biWidth = width;
    info.bmiHeader.biHeight = -height;  // top-down
    info.bmiHeader.biPlanes = 1;
    info.bmiHeader.biBitCount = 32;
    dc_ = CreateCompatibleDC(nullptr);
    bitmap_ = CreateDIBSection(dc_, &info, DIB_RGB_COLORS, &bits_, nullptr, 0);
    if (!dc_ || !bitmap_) return false;
    previous_ = SelectObject(dc_, bitmap_);
    const auto props = D2D1::RenderTargetProperties(
        D2D1_RENDER_TARGET_TYPE_DEFAULT,
        D2D1::PixelFormat(DXGI_FORMAT_B8G8R8A8_UNORM, D2D1_ALPHA_MODE_PREMULTIPLIED), 96.0f * scale,
        96.0f * scale);
    return SUCCEEDED(g.factory()->CreateDCRenderTarget(&props, &target_));
}

void Surface::begin(Graphics& g) {
    const RECT bounds{0, 0, width_, height_};
    target_->BindDC(dc_, &bounds);
    g.rt = target_.Get();
    g.dropBrush();
    g.rt->BeginDraw();
    g.rt->SetTransform(D2D1::Matrix3x2F::Identity());
    g.rt->SetTextAntialiasMode(D2D1_TEXT_ANTIALIAS_MODE_GRAYSCALE);
    g.rt->SetAntialiasMode(D2D1_ANTIALIAS_MODE_PER_PRIMITIVE);
    g.rt->Clear(D2D1::ColorF(0, 0, 0, 0));
}

bool Surface::end(Graphics& g) {
    const HRESULT hr = g.rt->EndDraw();
    g.rt = nullptr;
    g.dropBrush();
    if (hr == HRESULT(D2DERR_RECREATE_TARGET)) {
        g.dropImages();
        target_.Reset();
        width_ = height_ = 0;
    }
    return SUCCEEDED(hr);
}

}  // namespace echo
