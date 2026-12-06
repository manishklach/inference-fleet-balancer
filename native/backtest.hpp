#pragma once
#include "model.hpp"
#include <fstream>
#include <functional>
#include <iterator>
#include <limits>
#include <list>
#include <memory>
#include <queue>
#include <unordered_map>

namespace fleet {
class Cache {
    using Entry = std::pair<int, std::list<int>::iterator>;
    std::unordered_map<int, Entry> entries;
    std::list<int> lru;
    int tokens = 0;

  public:
    int hit(const Request &job) const {
        auto it = entries.find(job.session);
        return it == entries.end() ? 0 : std::min(job.prefix, it->second.first);
    }
    void touch(int session) { lru.splice(lru.end(), lru, entries.at(session).second); }
    void publish(int session, int length) {
        auto it = entries.find(session);
        if (it != entries.end()) {
            length = std::max(length, it->second.first);
            tokens -= it->second.first;
            lru.erase(it->second.second);
        }
        length = std::min(length, 65536);
        lru.push_back(session);
        entries[session] = {length, std::prev(lru.end())};
        tokens += length;
        while (tokens > 65536) {
            int victim = lru.front();
            tokens -= entries.at(victim).first;
            entries.erase(victim);
            lru.pop_front();
        }
    }
};

struct Worker {
    int kind;
    double launch, ready, free;
    Queue queue;
    Cache cache;
    Worker(int k, double time) : kind(k), launch(time), ready(time + chips[k].boot), free(ready) {}
    double bill(double end) const { return chips[kind].hourly * (std::max(end, free) - launch) / 3600; }
};
using Workers = std::vector<std::shared_ptr<Worker>>;
using Publication = std::tuple<double, size_t, std::weak_ptr<Worker>, int, int>;
struct Earlier {
    bool operator()(const Publication &a, const Publication &b) const {
        return std::tie(std::get<0>(a), std::get<1>(a)) > std::tie(std::get<0>(b), std::get<1>(b));
    }
};

struct Signals {
    double input = 0, uncached = 0, output = 0;
    int arrivals = 0, completions = 0, waiting = 0;
};
inline int extra(double ratio, double trigger, int base) {
    return ratio < trigger ? 0 : std::clamp(int(std::nearbyint(base * (ratio - 1))), 1, 3);
}
inline Counts target(const Model &model, int s, const Signals &recent, const Workers &workers,
                     double margin, int &fallbacks) {
    auto f = model.forecast[s];
    if (s == 0)
        return model.allocate(base_n[0] + 1, base_t[0], f.in, f.out, 1, margin, {}, fallbacks);
    auto prev = model.forecast[s - 1];
    double volume = 1 + (recent.arrivals / 300. / prev.arrivals - 1);
    double response =
        recent.completions ? (recent.output / 300.) * 300 / recent.completions / prev.length : 1;
    double in = f.in * volume, out = f.out * volume * (1 + (response - 1));
    double fraction = recent.input ? (recent.uncached / 300.) / (recent.input / 300.) : 1;
    int surge = std::max({extra(in * fraction / f.in, 1.5, base_n[s]),
                          extra(out / f.out, 1.9, base_n[s]), std::min(3, recent.waiting / 4)});
    Counts ready{};
    for (const auto &w : workers)
        if (w->ready <= s * slot_seconds)
            ++ready[w->kind];
    if (in == 0 && out == 0) {
        in = f.in;
        out = f.out;
    }
    return model.allocate(base_n[s] + 1 + surge, base_t[s], in, out, fraction, margin, ready, fallbacks);
}

template <class T> inline void audit_field(std::ostream *stream, const T &value) {
    stream->write(reinterpret_cast<const char *>(&value), sizeof(value));
}

struct Result {
    double cost = 0;
    int fallbacks = 0;
    size_t requests = 0;
    std::vector<double> spike_lags;
    double p95() {
        size_t rank = size_t(std::ceil(.95 * spike_lags.size())) - 1;
        std::nth_element(spike_lags.begin(), spike_lags.begin() + rank, spike_lags.end());
        return spike_lags[rank];
    }
};

inline void replay(const Day &day, int onset, int duration, const Model &model, double margin,
                   Result &result, std::ostream *audit) {
    Workers workers;
    std::priority_queue<Publication, std::vector<Publication>, Earlier> publications;
    using Completion = std::pair<double, int>;
    std::priority_queue<Completion, std::vector<Completion>, std::greater<Completion>> ends;
    std::priority_queue<double, std::vector<double>, std::greater<double>> starts;
    std::vector<double> all_lags;
    Signals recent;
    double cost = 0;
    size_t sequence = 0;
    for (int s = 0; s < 8; ++s) {
        double now = s * slot_seconds;
        while (!ends.empty() && ends.top().first < now) {
            if (ends.top().first >= now - 300) {
                recent.output += ends.top().second;
                ++recent.completions;
            }
            ends.pop();
        }
        while (!starts.empty() && starts.top() <= now)
            starts.pop();
        recent.waiting = int(starts.size());
        auto wanted = target(model, s, recent, workers, margin, result.fallbacks);
        recent = {};
        for (int k = 0; k < int(chips.size()); ++k) {
            int retained = 0;
            for (auto it = workers.begin(); it != workers.end();) {
                if ((*it)->kind == k && ++retained > wanted[k]) {
                    cost += (*it)->bill(now);
                    it = workers.erase(it);
                } else
                    ++it;
            }
            while (retained++ < wanted[k])
                workers.push_back(std::make_shared<Worker>(k, s == 0 ? -chips[k].boot : now));
        }
        for (const auto &job : day[s]) {
            double arrival = now + job.at;
            while (!publications.empty() && std::get<0>(publications.top()) <= arrival) {
                const auto &[end, number, owner, session, length] = publications.top();
                if (auto w = owner.lock())
                    w->cache.publish(session, length);
                publications.pop();
            }
            std::shared_ptr<Worker> selected;
            double best = std::numeric_limits<double>::infinity(), prediction = 0;
            int saved = 0;
            std::array<double, 5> predictions{};
            for (unsigned k = 0; k < chips.size(); ++k)
                predictions[k] =
                    job.input / chips[k].prefill + model.forecast[s].length / chips[k].decode;
            for (auto &w : workers) {
                w->queue.observe(arrival);
                int hit = w->cache.hit(job);
                double credit = hit / chips[w->kind].prefill;
                double score =
                    w->queue.estimate(arrival, w->ready, false) + predictions[w->kind] - credit;
                if (score < best) {
                    best = score;
                    selected = w;
                    saved = hit;
                    prediction = predictions[w->kind] - credit;
                }
            }
            auto &w = *selected;
            if (saved)
                w.cache.touch(job.session);
            int uncached = job.input - saved;
            double start = std::max(arrival, w.free);
            w.free = start + uncached / chips[w.kind].prefill + job.output / chips[w.kind].decode;
            w.queue.append(arrival, w.ready, w.free, prediction);
            publications.emplace(w.free, sequence++, selected, job.session, job.input + job.output);
            ends.emplace(w.free, job.output);
            if (start > arrival)
                starts.push(start);
            if (job.at >= slot_seconds - 300) {
                recent.input += job.input;
                recent.uncached += uncached;
                ++recent.arrivals;
            }
            double lag = w.free - arrival;
            if (s >= onset && s < onset + duration)
                result.spike_lags.push_back(lag);
            if (audit) {
                audit_field(audit, int32_t(s));
                audit_field(audit, job.at);
                audit_field(audit, int32_t(w.kind));
                audit_field(audit, start - arrival);
                audit_field(audit, w.free - start);
                all_lags.push_back(lag);
            }
            ++result.requests;
        }
    }
    double final_bill = 0;
    for (auto &w : workers)
        final_bill += w->bill(8 * slot_seconds);
    cost += final_bill;
    result.cost += cost;
    if (audit) {
        audit_field(audit, cost);
        audit->write(reinterpret_cast<const char *>(all_lags.data()), all_lags.size() * sizeof(double));
    }
}
} // namespace fleet
