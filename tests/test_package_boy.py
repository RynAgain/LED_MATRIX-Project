"""Package Boy: throws and scoring, hazards, days, bot, rendering and run loops."""

from unittest.mock import create_autospec

import pytest

from src.display import package_boy as pb
from src.display.package_boy import game as G
from src.display.package_boy.bot import Bot
from src.display.package_boy.game import Event, Game, Hazard, Input, Pirate
from src.display.package_boy.render import Renderer, render_street, tiny_width
from src.display.package_boy.street import LEFT, LOT, RIGHT, ROUTE_END, Street
from src.input.controller import Button, Controller, EventType, InputEvent
from src.simulator.matrix import RGBMatrix


def _driving(seed=0):
    game = Game(seed)
    game.hazards, game.pirates, game.bundles = [], [], []
    game.rocket_y = None
    game.phase = G.DRIVE
    game.van.speed = G.CRUISE
    return game


def _run(game, inp=Input(), seconds=1.0):
    events = []
    for _ in range(int(seconds * G.TICK_RATE)):
        events += game.step(inp)
    return events


def _kinds(events):
    return [e.kind for e in events]


def _customer(game, side):
    return next(h for h in game.street.houses if h.customer and h.side == side and h.y0 > 60)


def _land(game, x, y):
    events = []
    game._land(G.Package(x, y, 1, 0.0), events)
    return events


# -- street ---------------------------------------------------------------

def test_street_is_mirrored_and_staggered():
    street = Street(1)
    left = [h for h in street.houses if h.side == LEFT]
    right = [h for h in street.houses if h.side == RIGHT]
    assert len(left) == len(right)
    assert left[0].rect.x0 == pytest.approx(64.0 - right[0].rect.x1)
    assert right[0].y0 - left[0].y0 == pytest.approx(LOT / 2)
    assert street.customers()


def test_same_seed_same_street():
    a, b = Street(5), Street(5)
    assert [(h.customer, h.roof) for h in a.houses] == [(h.customer, h.roof) for h in b.houses]


# -- landing --------------------------------------------------------------

@pytest.mark.parametrize("where, outcome", [("porch", G.PORCH), ("window", G.WINDOW), ("lawn", G.LAWN)])
def test_landing_spot_sets_outcome(where, outcome):
    game = _driving()
    h = _customer(game, LEFT)
    x, y = {"porch": h.porch_center, "window": ((h.rect.x0 + h.rect.x1) / 2, (h.rect.y0 + h.rect.y1) / 2),
            "lawn": (h.lawn.x0 + 1.0, h.y0 + 1.0)}[where]
    _land(game, x, y)
    assert game.outcomes[h.index] == outcome
    assert game.score == G.POINTS[outcome]


def test_mailbox_and_bush():
    game = _driving()
    h = _customer(game, RIGHT)
    _land(game, *h.mailbox)
    assert game.outcomes[h.index] == G.MAILBOX and h.index in game.knocked
    bushy = next((x for x in game.street.houses if x.customer and x.bushes and x.index != h.index), None)
    if bushy is not None:
        _land(game, bushy.bushes[0].x, bushy.bushes[0].y)
        assert game.outcomes[bushy.index] == G.BUSH


def test_non_customer_window_is_a_bonus():
    game = _driving()
    h = next(h for h in game.street.houses if not h.customer)
    events = _land(game, (h.rect.x0 + h.rect.x1) / 2, (h.rect.y0 + h.rect.y1) / 2)
    assert _kinds(events) == ["vandal"] and game.score == G.VANDAL_POINTS[G.WINDOW]
    assert h.index in game.broken and h.index not in game.outcomes


def test_second_package_only_downgrades_on_a_window():
    game = _driving()
    h = _customer(game, LEFT)
    _land(game, *h.porch_center)
    assert _kinds(_land(game, *h.porch_center)) == ["thud"]
    _land(game, (h.rect.x0 + h.rect.x1) / 2, (h.rect.y0 + h.rect.y1) / 2)
    assert game.outcomes[h.index] == G.WINDOW


def test_pirate_steals_unless_bonked():
    game = _driving()
    h = _customer(game, LEFT)
    game.pirates = [Pirate(h)]
    assert _kinds(_land(game, *h.porch_center)) == ["stolen"]
    assert game.outcomes[h.index] == G.STOLEN

    game = _driving()
    h = _customer(game, LEFT)
    pirate = Pirate(h)
    game.pirates = [pirate]
    assert _kinds(_land(game, pirate.x, pirate.y)) == ["pirate_bonk"]
    _land(game, *h.porch_center)
    assert game.outcomes[h.index] == G.PORCH
    assert game.score == G.PIRATE_POINTS + G.POINTS[G.PORCH]


# -- throws and driving ----------------------------------------------------

@pytest.mark.parametrize("side", [LEFT, RIGHT])
def test_throw_arcs_sideways_and_lands_after_flight(side):
    game = _driving()
    van = game.van
    x0 = van.x
    inp = Input(throw_left=side == LEFT, throw_right=side == RIGHT)
    events = game.step(inp)
    assert "throw" in _kinds(events) and game.packages == G.START_PACKAGES - 1
    pkg = game.flying[0]
    _run(game, Input(), G.FLIGHT / 2)
    assert pkg.height() > 0.0
    _run(game, Input(), G.FLIGHT)
    assert game.flying == []
    assert (pkg.x - x0) * side == pytest.approx(G.REACH + G.VAN_W / 2, abs=0.6)


def test_held_button_throws_once_and_empty_van_cannot_throw():
    game = _driving()
    _run(game, Input(throw_right=True), 1.0)
    assert game.packages == G.START_PACKAGES - 1
    game.packages = 0
    game.step(Input())
    assert "empty" in _kinds(game.step(Input(throw_left=True)))


def test_gas_brake_and_steering():
    game = _driving()
    _run(game, Input(gas=True), 1.0)
    assert game.van.speed == G.FAST
    _run(game, Input(brake=True), 1.0)
    assert game.van.speed == G.SLOW
    _run(game, Input(steer=1.0), 2.0)
    assert game.van.x == G.VAN_MAX_X
    _run(game, Input(steer=-1.0), 2.0)
    assert game.van.x == G.VAN_MIN_X


def test_crash_costs_a_van_and_grants_invincibility():
    game = _driving()
    game.hazards = [Hazard("parked", game.van.x, game.van.y + 6.0)]
    events = _run(game, Input(), 1.0)
    assert _kinds(events).count("crash") == 1
    assert game.lives == G.LIVES - 1 and game.van.invincible > 0.0


def test_third_crash_deactivates():
    game = _driving()
    game.lives = 1
    game.hazards = [Hazard("parked", game.van.x, game.van.y + 6.0)]
    events = _run(game, Input(), 1.0)
    assert game.phase == G.OVER and game.result == G.CRASHED_OUT
    assert "over" in _kinds(events)


def test_pothole_slows_without_crashing():
    game = _driving()
    game.hazards = [Hazard("pothole", game.van.x, game.van.y + 5.0)]
    events = _run(game, Input(gas=True), 0.6)
    assert "pothole" in _kinds(events) and game.lives == G.LIVES
    assert game.van.speed <= G.SLOW + 1.0


def test_oncoming_car_wakes_and_drives_down():
    game = _driving()
    car = Hazard("car", G.VAN_MIN_X, game.van.y + G.WAKE_AHEAD - 1.0)
    game.hazards = [car]
    y0 = car.y
    game.van.x = G.VAN_MAX_X
    _run(game, Input(), 0.5)
    assert car.awake and car.y < y0


def test_dog_runs_across_when_the_van_nears_and_flees_when_hit():
    game = _driving()
    h = game.street.houses[0]
    dog = Hazard("dog", h.mailbox[0], game.van.y + G.DOG_WAKE - 1.0)
    dog.side = h.side
    game.hazards = [dog]
    events = game.step(Input())
    assert "bark" in _kinds(events) and dog.vx * h.side < 0.0
    _land(game, dog.x, dog.y)
    assert dog.scared and dog.vx * h.side > 0.0


def test_bundle_restocks_up_to_the_cap():
    game = _driving()
    game.packages = G.MAX_PACKAGES - 2
    game.bundles = [[game.van.x, game.van.y + 2.0]]
    assert "restock" in _kinds(game.step(Input()))
    assert game.packages == G.MAX_PACKAGES and game.bundles == []


def test_rocket_can_be_hit_for_a_bonus():
    game = _driving()
    game.rocket = G.Rocket(game.van.y + 4.0, 1)
    game.rocket.x = game.van.x + 5.0
    game.step(Input(throw_right=True))
    game.rocket.x = game.flying[0].x
    game.rocket.y = game.flying[0].y
    events = _run(game, Input(), 0.2)
    assert "rocket_hit" in _kinds(events) and game.score >= G.ROCKET_POINTS


# -- days -----------------------------------------------------------------

def test_intro_then_drive():
    game = Game(0)
    assert game.phase == G.INTRO
    events = _run(game, Input(), G.INTRO_TIME + 0.1)
    assert "go" in _kinds(events) and game.phase == G.DRIVE


def test_passed_customers_are_missed_and_bad_days_cancel():
    game = _driving()
    before = len(game.street.customers())
    game.van.y = ROUTE_END - 0.1
    events = _run(game, Input(), 0.2)
    assert "day_end" in _kinds(events) and game.phase == G.SUMMARY
    assert all(o == G.MISSED for o in game.outcomes.values())
    assert game.cancelled == before and not game.street.customers()
    _run(game, Input(), G.SUMMARY_TIME)
    assert game.phase == G.OVER and game.result == G.NO_CUSTOMERS


def test_perfect_day_wins_back_cancelled_customers():
    game = _driving()
    lost = game.street.customers()[0]
    lost.customer, lost.was_customer = False, True
    for h in game.street.customers():
        game.outcomes[h.index] = G.PORCH
    game._end_day([])
    assert game.perfect and lost.customer and game.restored == 1


def test_sunday_ends_the_week():
    game = _driving()
    game.day = len(G.DAYS) - 1
    for h in game.street.customers():
        game.outcomes[h.index] = G.PORCH
    game._end_day([])
    _run(game, Input(), G.SUMMARY_TIME + 0.1)
    assert game.phase == G.OVER and game.result == G.WEEK_DONE


def test_next_day_resets_route_but_keeps_score_and_vans():
    game = _driving()
    game.score, game.lives = 500, 2
    h = _customer(game, LEFT)
    game.outcomes[h.index] = G.PORCH
    game._end_day([])
    _run(game, Input(), G.SUMMARY_TIME + 0.1)
    assert game.day == 1 and game.phase == G.INTRO
    assert game.score == 500 and game.lives == 2 and game.outcomes == {}
    assert game.packages == G.START_PACKAGES and game.van.y == 0.0


def test_rating_averages_the_week():
    game = _driving()
    assert game.rating() == 5.0
    game.week_stars = [5, 1]
    game.outcomes = {0: G.LAWN}
    assert game.rating() == pytest.approx(3.0)


# -- bot ------------------------------------------------------------------

@pytest.mark.parametrize("seed", [1, 4])
def test_bot_plays_a_decent_week(seed):
    game, bot = Game(seed), Bot(0.8, seed)
    for _ in range(G.TICK_RATE * 60 * 6):
        game.step(bot.think(game))
        if game.phase == G.OVER:
            break
    assert game.phase == G.OVER and game.day >= 3
    assert game.rating() > 3.0


def test_bot_delivers_on_an_empty_street():
    game = _driving(2)
    bot = Bot(1.0, 0)
    while game.phase == G.DRIVE:
        game.step(bot.think(game))
    delivered = sum(1 for o in game.outcomes.values() if o in (G.PORCH, G.LAWN, G.MAILBOX))
    assert delivered >= 0.8 * len(game.outcomes)


# -- rendering ------------------------------------------------------------

def test_street_image_covers_the_route():
    img = render_street(Street(0))
    assert img.width == 64 and img.height > ROUTE_END


def test_renderer_handles_every_event_and_phase():
    game = _driving()
    renderer = Renderer(game, 0)
    kinds = ["delivered", "complaint", "vandal", "thud", "stolen", "pirate_bonk", "dog_scared",
             "restock", "crash", "pothole", "missed", "empty", "rocket_hit", "day_start", "go",
             "throw", "bark", "rocket", "day_end", "over"]
    renderer.observe([Event(k, 30.0, game.van.y + 5.0, 5) for k in kinds])
    dog = Hazard("dog", 30.0, game.van.y + 10.0)
    dog.side, dog.awake = LEFT, True
    game.hazards = [Hazard("car", 25.0, game.van.y + 20.0), Hazard("parked", 40.0, game.van.y + 15.0),
                    Hazard("pothole", 32.0, game.van.y + 8.0), dog]
    game.pirates = [Pirate(_customer(game, LEFT))]
    game.bundles = [[30.0, game.van.y + 12.0]]
    game.rocket = G.Rocket(game.van.y + 20.0, -1)
    game.step(Input(throw_left=True))
    game.broken.add(0)
    game.knocked.add(1)
    for phase in (G.INTRO, G.DRIVE):
        game.phase = phase
        renderer.update(game, 1 / 30)
        img = renderer.draw(game)
        assert img.size == (64, 64) and img.getbbox() is not None
    game.outcomes = {0: G.PORCH}
    game._end_day([])
    assert renderer.draw(game).size == (64, 64)
    for result in (G.WEEK_DONE, G.CRASHED_OUT, G.NO_CUSTOMERS):
        game.phase, game.result = G.OVER, result
        assert renderer.draw(game).size == (64, 64)


def test_tiny_text_width():
    assert tiny_width("MON") == 11
    assert tiny_width("4.2") == 9


# -- run loops ------------------------------------------------------------

def _controller(frames, held=(), quit_requested=False, direction=None):
    controller = create_autospec(Controller, instance=True)
    controller.poll_events.side_effect = frames
    controller.is_pressed.side_effect = lambda b: quit_requested or b in held
    controller.start_hold_seconds.return_value = 0
    controller.get_direction.return_value = direction
    return controller


def _patch_loop(monkeypatch, frames, game=None):
    stops = iter([False] * frames + [True])
    monkeypatch.setattr(pb, "should_stop", lambda: next(stops))
    monkeypatch.setattr(pb.time, "sleep", lambda _: None)
    monkeypatch.setattr(pb, "show_banner", lambda *a, **k: None)
    if game is not None:
        monkeypatch.setattr(pb, "Game", lambda *a: game)


@pytest.mark.parametrize("button, side", [(Button.A, RIGHT), (Button.B, LEFT)])
def test_interactive_tap_throws_that_way(monkeypatch, button, side):
    game = _driving()
    _patch_loop(monkeypatch, 1, game)
    matrix = create_autospec(RGBMatrix, instance=True)
    pb._run_interactive(matrix, _controller([[InputEvent(button, EventType.PRESSED, 0)]]))
    assert game.packages == G.START_PACKAGES - 1
    assert game.flying[0].vx * side > 0.0
    assert matrix.SetImage.call_count == 1


def test_interactive_quit(monkeypatch):
    _patch_loop(monkeypatch, 5)
    matrix = create_autospec(RGBMatrix, instance=True)
    pb._run_interactive(matrix, _controller([[]] * 5, quit_requested=True))
    matrix.SetImage.assert_not_called()


def test_interactive_returns_after_game_over(monkeypatch):
    game = _driving()
    game.phase, game.result = G.OVER, G.CRASHED_OUT
    frames = pb.OVER_FRAMES + 2
    _patch_loop(monkeypatch, frames + 5, game)
    matrix = create_autospec(RGBMatrix, instance=True)
    pb._run_interactive(matrix, _controller([[]] * (frames + 5)))
    assert matrix.SetImage.call_count == pb.OVER_FRAMES


@pytest.mark.parametrize("interactive", [False, True])
def test_run_renders_and_clears_matrix(monkeypatch, interactive):
    _patch_loop(monkeypatch, 2)
    matrix = create_autospec(RGBMatrix, instance=True)
    pb.run(matrix, duration=10, controller=_controller([[], []]) if interactive else None)
    assert matrix.SetImage.call_count == 2
    assert matrix.SetImage.call_args.args[0].getbbox() is not None
    matrix.Clear.assert_called_once()


def test_frame_runs_fixed_ticks():
    assert pb.TICKS_PER_FRAME * pb.FPS == G.TICK_RATE
    game = Game(0)
    pb._frame(game, Renderer(game, 0), lambda _t: Input())
    assert game.tick == pb.TICKS_PER_FRAME
