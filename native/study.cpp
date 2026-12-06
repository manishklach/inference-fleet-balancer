#include "backtest.hpp"
#include "parallel.hpp"
#include <iostream>
#include <numeric>

namespace fleet {
namespace {
struct Score {
    double bill, p95;
    int fallbacks;
    bool passes() const { return p95 <= 2.; }
};
using Cohort = std::vector<std::vector<Score>>;

Cohort evaluate(const Model &model, unsigned first, unsigned count, const std::vector<int> &margins,
                unsigned threads, bool print_seeds) {
    Cohort cohort(count);
    for_each_seed(count, threads, [&](unsigned index) {
        unsigned seed = first + index;
        TraceRandom rng(seed);
        std::array<Day, 4> days;
        for (int i = 0; i < 4; ++i)
            days[i] = sessions(rng, i + 1);
        auto &row = cohort[index];
        for (auto margin : margins) {
            Result r;
            for (int i = 0; i < 4; ++i)
                replay(days[i], i + 1, 3, model, margin / 100., r, nullptr);
            row.push_back({r.cost, r.p95(), r.fallbacks});
        }
    });
    if (print_seeds) {
        for (unsigned i = 0; i < count; ++i)
            for (size_t m = 0; m < margins.size(); ++m) {
                const auto &r = cohort[i][m];
                std::cout << "{\"seed\":" << first + i << ",\"margin\":" << margins[m]
                          << ",\"bill\":" << r.bill << ",\"p95\":" << r.p95
                          << ",\"fallbacks\":" << r.fallbacks << "}\n";
            }
    }
    return cohort;
}
size_t select_margin(const Cohort &cohort, const std::vector<size_t> &indices,
                     const std::vector<int> &margins, bool report) {
    std::pair<int, double> best{1, 0};
    size_t selected = 0;
    for (size_t m = 0; m < margins.size(); ++m) {
        int passes = 0;
        double cost = 0;
        for (auto i : indices) {
            passes += cohort[i][m].passes();
            cost += cohort[i][m].bill;
        }
        auto rank = std::make_pair(-passes, cost);
        if (rank < best) {
            best = rank;
            selected = m;
        }
        if (report)
            std::cout << "{\"validation_margin\":" << margins[m] << ",\"passes\":" << passes
                      << ",\"mean_bill\":" << cost / indices.size() << "}\n";
    }
    return selected;
}
std::pair<double, double> wilson(int passes, int n) {
    constexpr double z = 1.959963984540054;
    double p = double(passes) / n, scale = 1 + z * z / n, center = (p + z * z / (2 * n)) / scale;
    double radius = z * std::sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / scale;
    return {std::max(0., center - radius), std::min(1., center + radius)};
}
} // namespace

void reserve_study(const Model &model, unsigned threads, bool details) {
    const std::vector<int> grid = {35, 38, 40, 45, 50, 60};
    auto validation = evaluate(model, 1801, 24, grid, threads, details);
    std::vector<size_t> indices(validation.size());
    std::iota(indices.begin(), indices.end(), 0);
    auto chosen = select_margin(validation, indices, grid, true);
    TraceRandom resample(819);
    std::vector<int> winners(grid.size());
    for (int i = 0; i < 1000; ++i) {
        for (auto &j : indices)
            j = size_t(resample.uniform() * validation.size());
        ++winners[select_margin(validation, indices, grid, false)];
    }
    for (size_t m = 0; m < grid.size(); ++m)
        if (winners[m])
            std::cout << "{\"resampled_margin\":" << grid[m] << ",\"wins\":" << winners[m] << "}\n";
    auto test = evaluate(model, 1901, 48, {35, grid[chosen]}, threads, true);
    // Bootstrap whole paired seeds. Columns are both bills, incremental bill and pass gain.
    using Metrics = std::array<double, 4>;
    std::vector<Metrics> records;
    Metrics means{};
    int passed[2] = {}, recovered = 0, lost = 0;
    for (const auto &row : test) {
        int a = row[0].passes(), b = row[1].passes();
        passed[0] += a;
        passed[1] += b;
        recovered += (b > a);
        lost += (a > b);
        Metrics record = {row[0].bill, row[1].bill, row[1].bill - row[0].bill, double(b - a)};
        records.push_back(record);
        for (size_t k = 0; k < means.size(); ++k)
            means[k] += record[k] / test.size();
    }
    TraceRandom rng(819);
    std::array<std::vector<double>, 4> draws;
    for (int i = 0; i < 10000; ++i) {
        Metrics sample{};
        for (size_t j = 0; j < test.size(); ++j) {
            const auto &row = records[size_t(rng.uniform() * test.size())];
            for (size_t k = 0; k < means.size(); ++k)
                sample[k] += row[k] / test.size();
        }
        for (size_t k = 0; k < means.size(); ++k)
            draws[k].push_back(sample[k]);
    }
    std::cout << "{\"selected_margin\":" << grid[chosen] << ",\"recovered\":" << recovered
              << ",\"lost\":" << lost << ",\"passes\":[" << passed[0] << ',' << passed[1] << ']';
    const char *names[] = {"baseline_bill", "selected_bill", "extra_bill", "pass_gain"};
    for (size_t k = 0; k < means.size(); ++k) {
        std::sort(draws[k].begin(), draws[k].end());
        std::cout << ",\"" << names[k] << "\":[" << means[k] << ',' << draws[k][250] << ','
                  << draws[k][9750] << ']';
    }
    for (int k = 0; k < 2; ++k) {
        auto ci = wilson(passed[k], int(test.size()));
        std::cout << ",\"" << (k ? "selected" : "baseline") << "_pass_ci\":[" << ci.first << ','
                  << ci.second << ']';
    }
    std::cout << "}\n";
}
} // namespace fleet
