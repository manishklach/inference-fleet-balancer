#include "backtest.hpp"
#include "parallel.hpp"
#include <charconv>
#include <chrono>
#include <iomanip>
#include <iostream>
#include <string>
#include <thread>

namespace fleet {
void reserve_study(const Model &, unsigned, bool);
}

using Clock = std::chrono::steady_clock;
double seconds(Clock::time_point a, Clock::time_point b) {
    return std::chrono::duration<double>(b - a).count();
}

template <class T> T integer_arg(const std::string &value) {
    T parsed{};
    auto end = value.data() + value.size();
    auto status = std::from_chars(value.data(), end, parsed);
    if (status.ec != std::errc{} || status.ptr != end)
        throw std::invalid_argument("invalid integer: " + value);
    return parsed;
}

double real_arg(const std::string &value) {
    std::size_t consumed;
    double parsed = std::stod(value, &consumed);
    if (consumed != value.size() || !std::isfinite(parsed))
        throw std::invalid_argument("invalid number: " + value);
    return parsed;
}

int main(int argc, char **argv) try {
    if (argc >= 2 && std::string(argv[1]) == "--study") {
        std::cout << std::setprecision(17);
        unsigned threads = std::max(1u, std::thread::hardware_concurrency());
        bool details = false;
        for (int i = 2; i < argc; ++i) {
            std::string key = argv[i];
            if (key == "--details")
                details = true;
            else if (key == "--threads" && i + 1 < argc)
                threads = integer_arg<unsigned>(argv[++i]);
            else
                throw std::invalid_argument("invalid study option: " + key);
        }
        if (!threads)
            throw std::invalid_argument("threads must be positive");
        fleet::reserve_study(fleet::Model{}, threads, details);
        return 0;
    }
    unsigned seed = 1901;
    unsigned threads = std::max(1u, std::thread::hardware_concurrency());
    int seeds = 1, minutes = 45;
    double factor = 2.5;
    std::vector<double> margins = {35, 45};
    std::ofstream audit, input_audit;
    for (int i = 1; i < argc; ++i) {
        std::string key = argv[i];
        if (key == "--help") {
            std::cout
                << "fleet-backtest [--seed N] [--seeds N] [--threads N] [--minutes 45|60] [--factor X]"
                   " [--margins 35,45] [--audit FILE]\n  fleet-backtest --study [--threads N] "
                   "[--details]\n";
            return 0;
        }
        if (++i == argc)
            throw std::invalid_argument("missing value for " + key);
        std::string value = argv[i];
        if (key == "--seed")
            seed = integer_arg<unsigned>(value);
        else if (key == "--seeds")
            seeds = integer_arg<int>(value);
        else if (key == "--threads")
            threads = integer_arg<unsigned>(value);
        else if (key == "--minutes")
            minutes = integer_arg<int>(value);
        else if (key == "--factor")
            factor = real_arg(value);
        else if (key == "--margins") {
            margins.clear();
            std::istringstream parts(value);
            while (std::getline(parts, value, ','))
                margins.push_back(real_arg(value));
        } else if (key == "--audit" || key == "--input-audit") {
            auto &stream = key == "--audit" ? audit : input_audit;
            stream.exceptions(std::ios::badbit | std::ios::failbit);
            stream.open(value, std::ios::binary);
        } else
            throw std::invalid_argument("unknown option " + key);
    }
    if (!threads || seeds < 1 || uint64_t(seed) + seeds - 1 > UINT32_MAX ||
        (minutes != 45 && minutes != 60) || !(factor > 0 && factor <= 1000) || margins.empty() ||
        std::any_of(margins.begin(), margins.end(), [](double n) { return !std::isfinite(n) || n < 0; }))
        throw std::invalid_argument("invalid scenario");
    auto begin = Clock::now();
    fleet::Model model;
    auto trained = Clock::now();
    std::vector<std::string> rows(seeds);
    const bool auditing = audit.is_open() || input_audit.is_open();
    fleet::for_each_seed(seeds, auditing ? 1u : threads, [&](unsigned index) {
        auto start = Clock::now();
        fleet::TraceRandom rng(seed + index);
        std::array<fleet::Day, 4> windows;
        for (int d = 0; d < 4; ++d)
            windows[d] = fleet::sessions(rng, d + 1, minutes / 15, factor);
        std::ostringstream outcomes, fallbacks;
        outcomes << std::setprecision(17);
        size_t requests = 0;
        double replay_time = 0;
        for (auto margin : margins) {
            fleet::Result r;
            for (int d = 0; d < 4; ++d) {
                if (input_audit.is_open()) {
                    for (int slot = 0; slot < 8; ++slot) {
                        for (const auto &request : windows[d][slot]) {
                            fleet::audit_field(&input_audit, int32_t(slot));
                            fleet::audit_field(&input_audit, request.at);
                            fleet::audit_field(&input_audit, int32_t(request.input));
                            fleet::audit_field(&input_audit, int32_t(request.output));
                            fleet::audit_field(&input_audit, int32_t(request.session));
                            fleet::audit_field(&input_audit, int32_t(request.prefix));
                        }
                    }
                }
                auto launch = Clock::now();
                fleet::replay(windows[d], d + 1, minutes / 15, model, margin / 100, r,
                              audit.is_open() ? &audit : nullptr);
                replay_time += seconds(launch, Clock::now());
            }
            if (requests) {
                outcomes << ',';
                fallbacks << ',';
            }
            requests += r.requests;
            outcomes << '[' << r.cost << ',' << r.p95() << ']';
            fallbacks << r.fallbacks;
        }
        double training = seconds(begin, trained), backtest = seconds(start, Clock::now());
        std::ostringstream row;
        row << std::setprecision(17) << "{\"seed\":" << seed + index << ",\"training\":" << training
            << ",\"replay\":" << replay_time << ",\"backtest\":" << backtest
            << ",\"total\":" << training + backtest << ",\"requests\":" << requests << ",\"outcomes\":["
            << outcomes.str() << "],\"fallbacks\":[" << fallbacks.str() << "]}\n";
        rows[index] = row.str();
    });
    for (const auto &row : rows)
        std::cout << row;
    if (audit.is_open())
        audit.close();
    if (input_audit.is_open())
        input_audit.close();
} catch (const std::exception &e) {
    std::cerr << "fleet-backtest: " << e.what() << '\n';
    return 1;
}
