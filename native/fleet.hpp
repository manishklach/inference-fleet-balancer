#pragma once

#include <algorithm>
#include <cstddef>
#include <deque>
#include <utility>
#include <vector>

namespace fleet {

struct Queue {
    std::deque<std::pair<double, double>> pending;
    double predicted_work = 0;
    double head_start = 0;

    void observe(double now) {
        while (!pending.empty() && pending.front().first <= now) {
            head_start = pending.front().first;
            predicted_work -= pending.front().second;
            pending.pop_front();
        }
    }

    double estimate(double now, double ready, bool overdue) const {
        if (pending.empty()) return std::max(now, ready);
        const double duration = pending.front().second;
        const double elapsed = std::max(0.0, now - head_start);
        // Preserve operation order: rounding at ties can change dispatch.
        double start = std::max(now, ready) + predicted_work - std::min(elapsed, duration);
        if (overdue && elapsed >= duration) start += duration;
        return start;
    }

    void append(double arrival, double ready, double finish, double prediction) {
        if (pending.empty()) {
            head_start = std::max(arrival, ready);
            predicted_work = 0;
        }
        pending.emplace_back(finish, prediction);
        predicted_work += prediction;
    }
};

// Nearest-rank tail of a single-worker FCFS calibration trace.
inline double calibrated_p95(const std::vector<double>& work, const std::vector<double>& gaps,
                             double rate, std::size_t rank) {
    std::vector<double> delays;
    delays.reserve(work.size() - 512);
    double arrival = 0, finish = 0;
    for (std::size_t i = 0; i < work.size(); ++i) {
        arrival += gaps[i] / rate;
        finish = std::max(arrival, finish) + work[i];
        if (i >= 512) delays.push_back(finish - arrival);
    }
    std::nth_element(delays.begin(), delays.begin() + rank, delays.end());
    return delays[rank];
}
} // namespace fleet
