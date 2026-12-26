// Minimal JSON reader for the scene protocol. Portable, no dependencies.
#pragma once
#include <cmath>
#include <cstdlib>
#include <map>
#include <memory>
#include <string>
#include <vector>

namespace echo {

class Json {
public:
    enum class Type { Null, Bool, Number, String, Array, Object };

    Json() = default;
    Json(bool v) : type_(Type::Bool), bool_(v) {}
    Json(double v) : type_(Type::Number), num_(v) {}
    Json(int v) : type_(Type::Number), num_(v) {}
    Json(const char* v) : type_(Type::String), str_(v) {}
    Json(std::string v) : type_(Type::String), str_(std::move(v)) {}

    static Json array() { Json j; j.type_ = Type::Array; return j; }
    static Json object() { Json j; j.type_ = Type::Object; return j; }

    Type type() const { return type_; }
    bool isNull() const { return type_ == Type::Null; }
    bool isArray() const { return type_ == Type::Array; }
    bool isObject() const { return type_ == Type::Object; }
    bool isString() const { return type_ == Type::String; }
    bool isNumber() const { return type_ == Type::Number; }

    bool asBool(bool fallback = false) const {
        if (type_ == Type::Bool) return bool_;
        if (type_ == Type::Number) return num_ != 0;
        return fallback;
    }
    double asNumber(double fallback = 0) const { return type_ == Type::Number ? num_ : fallback; }
    float asFloat(float fallback = 0) const { return static_cast<float>(asNumber(fallback)); }
    int asInt(int fallback = 0) const { return static_cast<int>(std::lround(asNumber(fallback))); }
    const std::string& asString() const { return str_; }
    std::string str(const std::string& fallback = {}) const {
        return type_ == Type::String ? str_ : fallback;
    }

    const std::vector<Json>& items() const { return arr_; }
    std::size_t size() const { return type_ == Type::Array ? arr_.size() : obj_.size(); }

    const Json& at(std::size_t i) const {
        static const Json kNull;
        return (type_ == Type::Array && i < arr_.size()) ? arr_[i] : kNull;
    }
    const Json& operator[](const std::string& key) const {
        static const Json kNull;
        if (type_ != Type::Object) return kNull;
        auto it = obj_.find(key);
        return it == obj_.end() ? kNull : it->second;
    }
    bool has(const std::string& key) const {
        return type_ == Type::Object && obj_.find(key) != obj_.end();
    }

    void push(Json v) {
        type_ = Type::Array;
        arr_.push_back(std::move(v));
    }
    void set(const std::string& key, Json v) {
        type_ = Type::Object;
        obj_[key] = std::move(v);
    }

    static bool parse(const std::string& text, Json& out, std::string* error = nullptr);

private:
    Type type_{Type::Null};
    bool bool_{};
    double num_{};
    std::string str_;
    std::vector<Json> arr_;
    std::map<std::string, Json> obj_;

    bool parseValue(const std::string& s, std::size_t& i, int depth, std::string* error);
    bool parseString(const std::string& s, std::size_t& i, std::string& out);
    void skipSpace(const std::string& s, std::size_t& i) const {
        while (i < s.size() && (s[i] == ' ' || s[i] == '\t' || s[i] == '\n' || s[i] == '\r')) ++i;
    }
};

inline bool Json::parse(const std::string& text, Json& out, std::string* error) {
    std::size_t i = 0;
    out = Json();
    if (!out.parseValue(text, i, 0, error)) return false;
    out.skipSpace(text, i);
    if (i != text.size()) {
        if (error) *error = "trailing characters at offset " + std::to_string(i);
        out = Json();
        return false;
    }
    return true;
}

inline bool Json::parseString(const std::string& s, std::size_t& i, std::string& out) {
    if (i >= s.size() || s[i] != '"') return false;
    ++i;
    out.clear();
    while (i < s.size()) {
        const char c = s[i++];
        if (c == '"') return true;
        if (c != '\\') {
            out.push_back(c);
            continue;
        }
        if (i >= s.size()) return false;
        const char esc = s[i++];
        switch (esc) {
        case '"': out.push_back('"'); break;
        case '\\': out.push_back('\\'); break;
        case '/': out.push_back('/'); break;
        case 'b': out.push_back('\b'); break;
        case 'f': out.push_back('\f'); break;
        case 'n': out.push_back('\n'); break;
        case 'r': out.push_back('\r'); break;
        case 't': out.push_back('\t'); break;
        case 'u': {
            if (i + 4 > s.size()) return false;
            unsigned code = 0;
            for (int k = 0; k < 4; ++k) {
                const char h = s[i++];
                code <<= 4;
                if (h >= '0' && h <= '9') code |= unsigned(h - '0');
                else if (h >= 'a' && h <= 'f') code |= unsigned(h - 'a' + 10);
                else if (h >= 'A' && h <= 'F') code |= unsigned(h - 'A' + 10);
                else return false;
            }
            if (code >= 0xD800 && code <= 0xDBFF && i + 6 <= s.size() && s[i] == '\\' && s[i + 1] == 'u') {
                i += 2;
                unsigned low = 0;
                for (int k = 0; k < 4; ++k) {
                    const char h = s[i++];
                    low <<= 4;
                    if (h >= '0' && h <= '9') low |= unsigned(h - '0');
                    else if (h >= 'a' && h <= 'f') low |= unsigned(h - 'a' + 10);
                    else if (h >= 'A' && h <= 'F') low |= unsigned(h - 'A' + 10);
                    else return false;
                }
                code = 0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00);
            }
            if (code < 0x80) {
                out.push_back(char(code));
            } else if (code < 0x800) {
                out.push_back(char(0xC0 | (code >> 6)));
                out.push_back(char(0x80 | (code & 0x3F)));
            } else if (code < 0x10000) {
                out.push_back(char(0xE0 | (code >> 12)));
                out.push_back(char(0x80 | ((code >> 6) & 0x3F)));
                out.push_back(char(0x80 | (code & 0x3F)));
            } else {
                out.push_back(char(0xF0 | (code >> 18)));
                out.push_back(char(0x80 | ((code >> 12) & 0x3F)));
                out.push_back(char(0x80 | ((code >> 6) & 0x3F)));
                out.push_back(char(0x80 | (code & 0x3F)));
            }
            break;
        }
        default: return false;
        }
    }
    return false;
}

inline bool Json::parseValue(const std::string& s, std::size_t& i, int depth, std::string* error) {
    if (depth > 64) {
        if (error) *error = "nesting too deep";
        return false;
    }
    skipSpace(s, i);
    if (i >= s.size()) {
        if (error) *error = "unexpected end of input";
        return false;
    }
    const char c = s[i];
    if (c == '{') {
        type_ = Type::Object;
        ++i;
        skipSpace(s, i);
        if (i < s.size() && s[i] == '}') { ++i; return true; }
        while (true) {
            skipSpace(s, i);
            std::string key;
            if (!parseString(s, i, key)) {
                if (error) *error = "expected object key";
                return false;
            }
            skipSpace(s, i);
            if (i >= s.size() || s[i] != ':') {
                if (error) *error = "expected ':'";
                return false;
            }
            ++i;
            Json value;
            if (!value.parseValue(s, i, depth + 1, error)) return false;
            obj_[key] = std::move(value);
            skipSpace(s, i);
            if (i < s.size() && s[i] == ',') { ++i; continue; }
            if (i < s.size() && s[i] == '}') { ++i; return true; }
            if (error) *error = "expected ',' or '}'";
            return false;
        }
    }
    if (c == '[') {
        type_ = Type::Array;
        ++i;
        skipSpace(s, i);
        if (i < s.size() && s[i] == ']') { ++i; return true; }
        while (true) {
            Json value;
            if (!value.parseValue(s, i, depth + 1, error)) return false;
            arr_.push_back(std::move(value));
            skipSpace(s, i);
            if (i < s.size() && s[i] == ',') { ++i; continue; }
            if (i < s.size() && s[i] == ']') { ++i; return true; }
            if (error) *error = "expected ',' or ']'";
            return false;
        }
    }
    if (c == '"') {
        type_ = Type::String;
        return parseString(s, i, str_);
    }
    if (s.compare(i, 4, "true") == 0) { type_ = Type::Bool; bool_ = true; i += 4; return true; }
    if (s.compare(i, 5, "false") == 0) { type_ = Type::Bool; bool_ = false; i += 5; return true; }
    if (s.compare(i, 4, "null") == 0) { type_ = Type::Null; i += 4; return true; }
    const std::size_t start = i;
    if (i < s.size() && (s[i] == '-' || s[i] == '+')) ++i;
    bool digits = false;
    while (i < s.size() && ((s[i] >= '0' && s[i] <= '9') || s[i] == '.' || s[i] == 'e' || s[i] == 'E' ||
                            s[i] == '-' || s[i] == '+')) {
        if (s[i] >= '0' && s[i] <= '9') digits = true;
        ++i;
    }
    if (!digits) {
        if (error) *error = "unexpected character";
        return false;
    }
    type_ = Type::Number;
    num_ = std::strtod(s.substr(start, i - start).c_str(), nullptr);
    return true;
}

}  // namespace echo
