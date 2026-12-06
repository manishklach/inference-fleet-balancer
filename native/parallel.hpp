#pragma once
#include <algorithm>
#include <future>
#include <vector>

namespace fleet {
// Each index has one owner. The caller consumes indexed results after all lanes finish.
template <class Function> void for_each_seed(unsigned count, unsigned threads, Function run) {
    const unsigned workers = std::min(count, threads);
    auto lane = [&](unsigned first) {
        for (unsigned i = first; i < count; i += workers)
            run(i);
    };
    std::vector<std::future<void>> pending;
    for (unsigned i = 1; i < workers; ++i)
        pending.push_back(std::async(std::launch::async, lane, i));
    lane(0);
    for (auto &job : pending)
        job.get();
}
} // namespace fleet
