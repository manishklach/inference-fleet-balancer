# distutils: language = c++
from libcpp.vector cimport vector
from libcpp cimport bool as cppbool
from libc.math cimport INFINITY
from heapq import heappush
from math import ceil
from statistics import mean

cdef extern from "fleet.hpp" namespace "fleet":
    cdef cppclass Queue:
        void observe(double)
        double estimate(double, double, cppbool)
        void append(double, double, double, double) except +
    double calibrated_p95(const vector[double]&, const vector[double]&, double, size_t) except +

cdef class NativeWorker:
    cdef Queue queue
    cdef readonly Py_ssize_t kind
    cdef readonly double launch, actual_free

    def __init__(self, kind, launch, actual_free):
        self.kind = kind
        self.launch = launch
        self.actual_free = actual_free


def route_slot(workers, requests, chips, double expected_output, double now,
               slot, cache, track, completions, starts, on_request, latency, bint overdue):
    cdef vector[double] prefill, decode, startup, predicted
    cdef NativeWorker w, winner
    cdef Py_ssize_t k
    cdef double arrival, inp, actual_out, saved, score, best, start, uncached, prediction
    for p, d, _, boot in chips:
        prefill.push_back(p)
        decode.push_back(d)
        startup.push_back(boot)
    if not workers:
        raise ValueError("Routing requires at least one worker")
    for w in workers:
        if w is None or w.kind < 0 or w.kind >= <Py_ssize_t>prefill.size():
            raise ValueError("Worker kind is outside the supplied catalog")
    predicted.resize(prefill.size())
    for job in requests:
        offset = job[0]
        arrival = now + offset
        inp = job[1]
        actual_out = job[2]
        for k in range(<Py_ssize_t>prefill.size()):
            predicted[k] = inp / prefill[k] + expected_output / decode[k]
        if cache is not None:
            cache.advance(arrival)
        best = INFINITY
        winner = None
        for w in workers:
            k = w.kind
            w.queue.observe(arrival)
            saved = cache.estimate(w, job) / prefill[k] if cache is not None else 0
            score = w.queue.estimate(arrival, w.launch + startup[k], overdue) + predicted[k] - saved
            if winner is None or score < best:
                best = score
                winner = w
        w = winner
        k = w.kind
        start = max(arrival, w.actual_free)
        uncached = inp if cache is None else cache.dispatch(w, job, arrival)
        w.actual_free = start + uncached / prefill[k] + actual_out / decode[k]
        if cache is not None:
            cache.on_finish(w, job, w.actual_free)
        if track:
            heappush(completions, (w.actual_free, job[2]))
            if start > arrival:
                heappush(starts, start)
        prediction = predicted[k]
        if cache is not None and cache.aware_routing:
            prediction -= (inp - uncached) / prefill[k]
        w.queue.append(arrival, w.launch + startup[k], w.actual_free, prediction)
        latency.append(w.actual_free - arrival)
        if on_request is not None:
            on_request(slot, offset, k, start - arrival, w.actual_free - start)


def load_curve(samples, chip, output_length, mean_output):
    work_list = [inp / chip[0] + out * output_length / mean_output / chip[1]
                 for inp, out, _ in samples]
    if len(work_list) <= 512:
        raise ValueError("Calibration requires more than 512 samples")
    cdef vector[double] work = work_list
    cdef vector[double] gaps = [s[2] for s in samples]
    cdef double avg = mean(work_list)
    cdef double rate
    cdef size_t rank = ceil(.95 * (len(samples) - 512)) - 1
    curve = []
    for pct in range(5, 100, 5):
        rate = pct / 100 / avg
        curve.append((rate, calibrated_p95(work, gaps, rate, rank)))
    return curve


def choose_counts(options, double required, shares, current):
    cdef vector[double] rates = shares
    cdef Py_ssize_t i, size = len(shares)
    cdef double capacity, retained, floor = 0
    if current is not None:
        for i in range(size):
            floor += current[i] * rates[i]
        floor = min(floor, required)
    for _, counts in options:
        capacity = retained = 0
        for i in range(size):
            capacity += <double>counts[i] * rates[i]
            if current is not None:
                retained += <double>min(current[i], counts[i]) * rates[i]
        if capacity >= required - 1e-9 and retained >= floor - 1e-9:
            return counts
    return None
