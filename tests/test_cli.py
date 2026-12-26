import threading

from generator.cli import run
from generator.config import ClickHouseSettings, GeneratorSettings, Settings


class RecordingSink:
    def __init__(self, stop, start_id=100):
        self.stop = stop
        self.start_id = start_id
        self.batches = []
        self.heroes = []
        self.players = []
        self.saved_weights = None
        self.saved_delta_probabilities = None
        self.saved_time = None
        self.closed = False

    def setup(self, heroes, players):
        self.heroes, self.players = list(heroes), list(players)

    def next_match_id(self):
        return self.start_id

    def load_hero_weights_prob_delta(self):
        # Пустые словари позволят cli.py подставить defaults.
        return {}, {}

    def load_time(self):
        return None

    def write_facts(self, facts):
        self.batches.append(list(facts))
        self.stop.set()  # одного батча достаточно

    def save_hero_weights_delta_prob(self, weights, delta_probabilities):
        self.saved_weights = dict(weights)
        self.saved_delta_probabilities = dict(delta_probabilities)

    def save_time(self, state):
        self.saved_time = state

    def close(self, state, weights, delta_probabilities):
        # Соответствует текущему вызову close(...) в cli.py.
        self.saved_time = state
        self.saved_weights = dict(weights)
        self.saved_delta_probabilities = dict(delta_probabilities)
        self.closed = True


def make_settings(**overrides):
    generator = GeneratorSettings(
        _env_file=None,
        batch_size=5,
        interval_seconds=0.0,
        players_count=10,
        **overrides,
    )
    return Settings(generator=generator, clickhouse=ClickHouseSettings(_env_file=None))


def test_run_writes_one_batch_and_closes_sink(monkeypatch):
    monkeypatch.setattr("generator.cli.activity_factor", lambda now: 1.0)

    stop = threading.Event()
    sink = RecordingSink(stop)
    run(make_settings(), stop, sink)

    assert len(sink.batches) == 1
    assert [f.match_id for f in sink.batches[0]] == [100, 101, 102, 103, 104]
    assert len(sink.players) == 10
    assert sink.closed


def test_run_does_nothing_if_already_stopped():
    stop = threading.Event()
    stop.set()
    sink = RecordingSink(stop)
    run(make_settings(), stop, sink)

    assert sink.batches == []
    assert sink.closed
