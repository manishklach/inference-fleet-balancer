"""Worker-local append-only conversation prefixes and their dispatch telemetry."""
from collections import OrderedDict, deque
from heapq import heappop, heappush
from itertools import count


class PrefixCache:
    def __init__(self, aware_routing, token_limit=65536):
        if type(token_limit) is not int or token_limit <= 0:
            raise ValueError('Cache capacity must be a positive token count')
        self.aware_routing = aware_routing
        self.token_limit = token_limit
        self.entries = {}
        self.sizes = {}
        self.events = []
        self.sequence = count()
        self.ingress = deque()
        self.raw = self.saved = 0

    def keep_workers(self, workers):
        self.entries = {w: self.entries.get(w, OrderedDict()) for w in workers}
        self.sizes = {w: self.sizes.get(w, 0) for w in workers}

    def advance(self, now):
        while self.events and self.events[0][0] <= now:
            _, _, worker, session, length = heappop(self.events)
            entries = self.entries.get(worker)
            if entries is None:
                continue
            old = entries.pop(session, 0)
            length = min(self.token_limit, max(length, old))
            self.sizes[worker] += length - old
            entries[session] = length
            while self.sizes[worker] > self.token_limit:
                _, removed = entries.popitem(last=False)
                self.sizes[worker] -= removed

    def hit(self, worker, job):
        return min(job[4], self.entries[worker].get(job[3], 0))

    def estimate(self, worker, job):
        return self.hit(worker, job) if self.aware_routing else 0

    def dispatch(self, worker, job, now):
        saved = self.hit(worker, job)
        if saved:
            self.entries[worker].move_to_end(job[3])
        uncached = job[1] - saved
        self.raw += job[1]
        self.saved += saved
        self.ingress.append((now, uncached))
        return uncached

    def on_finish(self, worker, job, finish):
        heappush(self.events, (finish, next(self.sequence), worker, job[3], job[1] + job[2]))

    def recent_uncached(self, now, window):
        while self.ingress and self.ingress[0][0] < now - window:
            self.ingress.popleft()
        return sum(tokens for _, tokens in self.ingress) / window
