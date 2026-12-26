#include <cstdio>
#include <cstdlib>
#include <string>
#include "../src/anim.h"
#include "../src/json.h"

// Not assert(): the checks must also run in Release builds.
#define CHECK(x) do { if (!(x)) { std::printf("FAIL line %d: %s\n", __LINE__, #x); std::exit(1); } } while (0)

int main() {
    using namespace echo;

    // Spring settles for every preset at every frame rate and never overshoots wildly.
    for (float fps : {10.0f, 30.0f, 60.0f, 144.0f, 240.0f}) {
        Spring s;
        s.snap(250);
        s.target = 540;
        float peak = 0;
        for (float t = 0; t < 2.0f; t += 1 / fps) {
            s.step(1 / fps, 0.42f, 0.82f);
            peak = std::max(peak, s.value);
        }
        CHECK(s.settled());
        CHECK(peak < 600);
    }

    // A huge dt (sleep/resume) must not explode.
    Spring jump;
    jump.target = 100;
    jump.step(5.0f, 0.4f, 0.8f);
    CHECK(jump.value <= 200);

    // JSON: nested scene frame with escaped text and numbers.
    const std::string frame =
        R"({"t":"scene","ops":[["rrect",0,0,10,10,3,"#112233"],["text","a\"b",1,2,3,4,12,"#ffffff","center",true]],)"
        R"("hits":[["tab.media",0,0,40,20]],"shape":[0,0,300,40]})";
    Json json;
    std::string error;
    CHECK(Json::parse(frame, json, &error));
    CHECK(json["t"].str() == "scene");
    CHECK(json["ops"].size() == 2);
    CHECK(json["ops"].at(1).at(1).str() == "a\"b");
    CHECK(json["ops"].at(0).at(6).str() == "#112233");
    CHECK(json["hits"].at(0).at(0).str() == "tab.media");
    CHECK(json["shape"].at(2).asInt() == 300);
    CHECK(json["missing"]["deeper"].isNull());

    Json bad;
    CHECK(!Json::parse("{\"a\":}", bad, &error));
    CHECK(!error.empty());

    std::puts("all core tests passed");
    return 0;
}
