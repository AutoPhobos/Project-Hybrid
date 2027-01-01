"""Runs the controller against the simulated car, much faster than real time."""

from dataclasses import replace

from project_hybrid.controller import Controller
from project_hybrid.protocol import SEND_INTERVAL_S
from project_hybrid.settings import Settings, load_training
from project_hybrid.simcar import SimCar
from project_hybrid.tiles import load_tiles
from project_hybrid.trackmap import TrackStore


def without_limits(track):
    """The same track, but no curve is ever too fast."""
    return tuple(replace(piece, max_speed=9) for piece in track)


class Simulation:
    def __init__(self, folder, car=None, training="normal", **settings):
        self.now = 1000.0
        self.car = car or SimCar()
        self.store = TrackStore(folder, "car", slowest=20)
        self.controller = Controller(Settings(**settings), load_tiles(), self.store, clock=lambda: self.now)
        self.controller.training = load_training()[training]
        self.top_throttle = 0
        self.run(0.5)  # the first telemetry arrives

    def run(self, seconds, until=lambda: False):
        """Returns True as soon as the condition is met, False after the given time."""
        end = self.now + seconds
        while self.now < end:
            self.car.receive(self.controller.next_command())
            self.top_throttle = max(self.top_throttle, self.controller.throttle)
            self.now += SEND_INTERVAL_S
            for data in self.car.step(SEND_INTERVAL_S):
                self.controller.on_data(data)
            if until():
                return True
        return False

    def run_until_stopped(self, seconds=300):
        assert self.run(seconds, until=lambda: not self.controller.driving), "the car is still driving"
        return self.stop_reason()

    def stop_reason(self):
        return [event for event in self.controller.events if event.startswith("Stopped")][-1]

    def run_until_learned(self, seconds=300):
        """Learning is over when race mode starts."""
        assert self.run(seconds, until=lambda: self.controller.driver.mode == "racing"), self.controller.events
