#pragma once
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <random>
#include <sstream>
#include <tuple>
#include <vector>

namespace fleet {
// The frozen experiment uses Python 3.11 Random(integer). std::mt19937's
// single-integer seed constructor uses a different state initialization.
class TraceRandom {
    std::mt19937 engine;

  public:
    explicit TraceRandom(uint32_t seed) {
        std::array<uint32_t, 624> state{};
        state[0] = 19650218u;
        for (unsigned i = 1; i < state.size(); ++i)
            state[i] = 1812433253u * (state[i - 1] ^ (state[i - 1] >> 30)) + i;
        unsigned i = 1;
        auto advance = [&] {
            if (++i == state.size()) {
                state[0] = state.back();
                i = 1;
            }
        };
        for (unsigned j = 0; j < state.size(); ++j) {
            state[i] = (state[i] ^ ((state[i - 1] ^ (state[i - 1] >> 30)) * 1664525u)) + seed;
            advance();
        }
        for (unsigned j = 1; j < state.size(); ++j) {
            state[i] = (state[i] ^ ((state[i - 1] ^ (state[i - 1] >> 30)) * 1566083941u)) - i;
            advance();
        }
        state[0] = 0x80000000u;
        std::stringstream encoded;
        for (auto n : state)
            encoded << n << ' ';
        encoded << state.size();
        encoded >> engine;
    }
    double uniform() {
        const auto a = engine() >> 5;
        const auto b = engine() >> 6;
        return (a * 67108864. + b) / 9007199254740992.;
    }
    double exponential(double rate) { return -std::log(1. - uniform()) / rate; }
    int turns() {
        unsigned draw;
        do {
            draw = engine() >> 30;
        } while (draw >= 3);
        return 3 + draw;
    }
    int tokens(double mu, double sigma) {
        while (true) {
            double u = uniform(), v = 1. - uniform();
            double z = 1.7155277699214135 * (u - .5) / v;
            if (z * z / 4. <= -std::log(v))
                return std::max(1, int(std::nearbyint(std::exp(mu + z * sigma))));
        }
    }
};

struct Request {
    double at;
    int input, output, session, prefix;
};
using Day = std::array<std::vector<Request>, 8>;
constexpr int slot_seconds = 900;
inline Day sessions(TraceRandom &rng, int onset = -1, int duration = 3, double factor = 2.5) {
    constexpr double rates[] = {1, 1.25, 1.75, 2.25, 2, 1.5, 1.25, 1};
    Day day;
    int id = 0;
    for (int slot = 0; slot < 8; ++slot) {
        for (double start = rng.exponential(rates[slot]); start < slot_seconds;
             start += rng.exponential(rates[slot])) {
            double time = slot * slot_seconds + start;
            int prefix = 0, turns = rng.turns();
            for (int turn = 0; turn < turns; ++turn) {
                int s = int(time / slot_seconds);
                if (s >= 8)
                    break;
                int input = prefix + rng.tokens(turn ? 4.9 : 6.6, .45);
                int output = rng.tokens(4.15 + .08 * s, .8);
                if (onset >= 0 && s >= onset && s < onset + duration)
                    output = int(std::nearbyint(output * factor));
                day[s].push_back({time - s * slot_seconds, input, output, id, prefix});
                prefix = input + output;
                time += 25 + 45 * rng.uniform();
            }
            ++id;
        }
    }
    for (auto &slot : day)
        std::sort(slot.begin(), slot.end(), [](const Request &a, const Request &b) {
            return std::tie(a.at, a.input, a.output, a.session, a.prefix) <
                   std::tie(b.at, b.input, b.output, b.session, b.prefix);
        });
    return day;
}
} // namespace fleet
