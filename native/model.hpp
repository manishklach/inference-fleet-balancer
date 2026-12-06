#pragma once
#include "fleet.hpp"
#include "traffic.hpp"

namespace fleet {
struct Chip {
    double prefill, decode, hourly, boot;
    int limit;
};
// Frozen example_accelerators.json experiment, in catalog insertion order.
constexpr std::array<Chip, 5> chips = {{{6000, 1000, 3, 120, 5},
                                        {9000, 400, 2, 240, 4},
                                        {6500, 850, 2.65, 150, 3},
                                        {8200, 650, 2.4, 180, 3},
                                        {5000, 1150, 2.85, 160, 2}}};
using Counts = std::array<int, 5>;
constexpr Counts maximum = {5, 4, 3, 3, 2};
constexpr std::array<int, 10> lengths = {64, 96, 128, 160, 192, 224, 256, 320, 384, 512};
constexpr int base_n[] = {1, 2, 2, 2, 2, 2, 2, 2};
constexpr int base_t[] = {0, 0, 1, 1, 1, 0, 0, 0};
struct Forecast {
    double in, out, length, arrivals;
};

class Model {
    double mean_input;
    std::array<std::array<double, 10>, 5> safe{};
    std::vector<std::pair<double, Counts>> options;
    void enumerate(Counts counts, unsigned k, double cost) {
        if (k == chips.size()) {
            if (cost > 0)
                options.emplace_back(cost, counts);
            return;
        }
        for (int n = 0; n <= chips[k].limit; ++n) {
            counts[k] = n;
            enumerate(counts, k + 1, cost + n * chips[k].hourly);
        }
    }

  public:
    std::array<Forecast, 8> forecast{};
    Model() {
        TraceRandom training(7), sample_rng(917);
        struct Totals {
            double in = 0, out = 0, n = 0;
        };
        std::array<Totals, 8> totals{};
        std::vector<std::pair<int, int>> population;
        for (int d = 0; d < 7; ++d) {
            Day day = sessions(training);
            for (int s = 0; s < 8; ++s)
                for (const auto &job : day[s]) {
                    auto &t = totals[s];
                    t.in += job.input;
                    t.out += job.output;
                    ++t.n;
                    population.emplace_back(job.input, job.output);
                }
        }
        for (int s = 0; s < 8; ++s) {
            auto t = totals[s];
            forecast[s] = {t.in / 6300, t.out / 6300, t.out / t.n, t.n / 7 / 900};
        }
        std::vector<std::pair<int, int>> samples;
        double in = 0, out = 0;
        for (int i = 0; i < 4608; ++i) {
            auto job = population[size_t(sample_rng.uniform() * population.size())];
            samples.push_back(job);
            in += job.first;
            out += job.second;
        }
        mean_input = in / samples.size();
        double mean_output = out / samples.size();
        std::vector<double> gaps(samples.size());
        for (double &g : gaps)
            g = sample_rng.exponential(1);
        for (unsigned k = 0; k < chips.size(); ++k) {
            for (unsigned b = 0; b < lengths.size(); ++b) {
                std::vector<double> work;
                double sum = 0, correction = 0;
                for (auto job : samples) {
                    double w = job.first / chips[k].prefill +
                               job.second * lengths[b] / mean_output / chips[k].decode;
                    work.push_back(w);
                    double next = sum + w;
                    correction += (sum >= w) ? (sum - next) + w : (w - next) + sum;
                    sum = next;
                }
                double avg = (sum + correction) / samples.size();
                size_t rank = size_t(std::ceil(.95 * (work.size() - 512))) - 1;
                for (int pct = 5; pct <= 95; pct += 5) {
                    double rate = pct / 100. / avg;
                    if (calibrated_p95(work, gaps, rate, rank) <= 2)
                        safe[k][b] = rate;
                }
            }
        }
        enumerate({}, 0, 0);
        std::sort(options.begin(), options.end());
    }

    Counts allocate(int n, int t, double in, double out, double fraction, double margin,
                    const Counts &current, int &fallbacks) const {
        double arrivals = in / mean_input;
        auto b = std::lower_bound(lengths.begin(), lengths.end(), out / arrivals) - lengths.begin();
        if (b < int(lengths.size())) {
            double required = std::max(arrivals, n * safe[0][b] + t * safe[1][b]) * (1 + margin);
            std::array<double, 5> shares{};
            double warm = 0;
            for (unsigned k = 0; k < chips.size(); ++k) {
                auto c = chips[k];
                shares[k] = safe[k][b];
                if (fraction < 1)
                    shares[k] = shares[k] * (in / c.prefill + out / c.decode) /
                                std::max(1e-12, in * fraction / c.prefill + out / c.decode);
                warm += current[k] * shares[k];
            }
            for (const auto &option : options) {
                double retained = 0, capacity = 0;
                for (unsigned k = 0; k < chips.size(); ++k) {
                    retained += std::min(current[k], option.second[k]) * shares[k];
                    capacity += option.second[k] * shares[k];
                }
                if (retained >= std::min(warm, required) - 1e-9 && capacity >= required - 1e-9)
                    return option.second;
            }
        }
        ++fallbacks;
        return maximum;
    }
};
} // namespace fleet
