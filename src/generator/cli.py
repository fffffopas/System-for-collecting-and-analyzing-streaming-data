from __future__ import annotations

import logging
import random
import signal
import threading
from datetime import UTC, datetime, timedelta

from generator.config import Settings, get_settings
from generator.generation.anomaly import AnomalyPolicy
from generator.generation.defaults import HERO_BASE_PICK_WEIGHT, HERO_WINRATE_BONUS
from generator.generation.match_generator import MatchGenerator
from generator.generation.metrics import DotaProfile
from generator.generation.population import make_heroes, make_players
from generator.generation.seasonality import activity_factor, make_patch
from generator.logging_setup import setup_logging
from generator.models import ClockState
from generator.retry import RetryError, RetryPolicy
from generator.storage import ClickHouseSink, LogSink, Sink

logger = logging.getLogger(__name__)


def build_retry(settings: Settings) -> RetryPolicy:
    cfg = settings.generator
    return RetryPolicy(
        max_attempts=cfg.retry_max_attempts,
        base_delay=cfg.retry_base_delay,
        max_delay=cfg.retry_max_delay,
        backoff_factor=cfg.retry_backoff_factor,
    )


def build_sink(settings: Settings, retry: RetryPolicy) -> Sink:
    if settings.generator.dry_run:
        return LogSink()
    return ClickHouseSink.from_settings(settings.clickhouse, retry)


def run(settings: Settings, stop: threading.Event, sink: Sink | None = None) -> None:
    """Основной цикл: генерируем батч -> пишем в sink -> ждём interval."""
    cfg = settings.generator
    rng = random.Random(cfg.seed)

    profile = DotaProfile()
    policy = AnomalyPolicy(cfg.anomaly_probability, cfg.anomaly_strength)

    heroes = make_heroes()
    players = make_players(cfg.players_count, profile, rng)

    now = datetime.now(UTC)
    latest_heroes_weights, latest_delta_probabilities = (
        profile.hero_pick_weights,
        profile.hero_winrate_bonus,
    )

    sink = sink or build_sink(settings, build_retry(settings))

    try:
        sink.setup(heroes, players)
        generator = MatchGenerator(
            profile, policy, rng, start_match_id=sink.next_match_id()
        )

        latest_heroes_weights, latest_delta_probabilities = (
            sink.load_hero_weights_prob_delta()
        )
        if not latest_heroes_weights:
            latest_heroes_weights = HERO_BASE_PICK_WEIGHT.copy()

        if not latest_delta_probabilities:
            latest_delta_probabilities = HERO_WINRATE_BONUS.copy()

        profile.hero_pick_weights = latest_heroes_weights
        profile.hero_winrate_bonus = latest_delta_probabilities

        clock_state = sink.load_time()
        now = clock_state.simulated_time if clock_state else datetime.now(UTC)

        logger.info(
            "Старт: batch_size=%d, interval=%.1fs, seed=%d, dry_run=%s",
            cfg.batch_size,
            cfg.interval_seconds,
            cfg.seed,
            cfg.dry_run,
        )
        while not stop.is_set():
            count = max(1, int(cfg.batch_size * activity_factor(now)))
            now += timedelta(days=rng.uniform(1 / 16, 3 / 16))
            patch = make_patch(
                year=now.year,
                month=now.month,
                heroes=heroes,
                seed=cfg.seed,
                major=(now.month == 1),
            )

            profile.hero_pick_weights = {
                hero.hero_name: profile.hero_pick_weights.get(
                    hero.hero_name, HERO_BASE_PICK_WEIGHT.get(hero.hero_name, 1.0)
                )
                * patch.hero_changes[hero.hero_name].pick_weight
                for hero in heroes
            }

            profile.hero_winrate_bonus = {
                hero.hero_name: profile.hero_winrate_bonus.get(hero.hero_name, 0.0)
                + +patch.hero_changes[hero.hero_name].winrate_delta
                for hero in heroes
            }

            weights = [profile.hero_pick_weights[hero.hero_name] for hero in heroes]

            batch = [
                generator.generate(
                    rng.choice(players),
                    rng.choices(heroes, weights=weights, k=1)[0],
                    now + timedelta(seconds=rng.randint(-30, 30)),
                )
                for _ in range(count)
            ]

            sink.write_facts(batch)
            # sink.save_hero_weights_delta_prob(profile.hero_pick_weights, profile.hero_winrate_bonus)
            # sink.save_time(ClockState(simulated_time=now))

            logger.info(
                "Записан батч: %d матчей (match_id %d..%d), обновлена последняя версия весов",
                len(batch),
                batch[0].match_id,
                batch[-1].match_id,
            )
            stop.wait(cfg.interval_seconds)
    finally:
        sink.close(
            ClockState(simulated_time=now),
            profile.hero_pick_weights,
            profile.hero_winrate_bonus,
        )


def main() -> int:
    settings = get_settings()
    setup_logging(settings.generator.log_level)

    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())

    try:
        run(settings, stop)
    except RetryError:
        logger.exception("Не удалось выполнить операцию после всех повторов")
        return 1
    logger.info("Остановлено пользователем")
    return 0
