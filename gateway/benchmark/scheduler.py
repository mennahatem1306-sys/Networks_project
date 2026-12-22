"""Clock and pacing primitives. All request timestamps use monotonic nanoseconds."""

from time import perf_counter_ns, sleep


class RealClock:
    def now_ns(self):
        return perf_counter_ns()

    def wait_ns(self, duration):
        sleep(max(duration, 0) / 1_000_000_000)


class VirtualClock:
    """Advance deterministically for software checks; never a hardware measurement."""

    def __init__(self):
        self.now = 0

    def now_ns(self):
        return self.now

    def wait_ns(self, duration):
        self.now += max(duration, 1)


class Scheduler:
    def __init__(self, config, started_ns):
        self.interval = 1_000_000_000 // config.request_rate
        self.started = started_ns
        self.last_dispatch = None

    def scheduled(self, seq):
        return self.started + seq * self.interval

    def due(self, seq):
        paced = self.started if self.last_dispatch is None else self.last_dispatch + self.interval
        return max(self.scheduled(seq), paced)

    def dispatched(self, now):
        self.last_dispatch = now
