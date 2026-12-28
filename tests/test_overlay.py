import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
from detector import SAME_RUNE, Detector, similarity
from learn import cut, learn
from tracker import Tracker, closest, load_known, same_remnant

REF = cv2.imread(str(Path(__file__).with_name("reference.png")))
SHORT = cv2.imread(str(Path(__file__).with_name("short.png")))     # rewards beside the runes


def screen(scale=1.0, size=(1440, 2560), at=(100, 60), panel=REF):
    """The panel pasted on a noisy game-sized screen."""
    rng = np.random.default_rng(1)
    noise = rng.integers(0, 256, (size[0] // 8, size[1] // 8, 3), np.uint8)
    out = cv2.resize(noise, size[::-1], interpolation=cv2.INTER_CUBIC)
    p = cv2.resize(panel, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
    h, w = min(p.shape[0], size[0] - at[1]), min(p.shape[1], size[1] - at[0])
    out[at[1]:at[1] + h, at[0]:at[0] + w] = p[:h, :w]
    return out


def slots(rows):
    return [(len(r.tiles), [i for i, t in enumerate(r.tiles) if t.carried]) for r in rows]


@pytest.mark.parametrize("scale,size", [
    (1, (1440, 2560)), (.75, (1080, 1920)), (1.5, (2160, 3840)), (1, (1440, 3440)),
    (.83, (1440, 2560)), (1.17, (1440, 2560)), (.75, (1440, 2560))])
def test_reads_rows_at_any_size(scale, size):
    assert slots(Detector().search(screen(scale, size))) == [(6, [2]), (6, [2])]


def test_recovers_from_a_wrong_size():
    d = Detector()
    d.ratio = 0.07
    for _ in range(130):
        rows = d.scan(REF)
    assert slots(rows) == [(6, [2]), (6, [2])]


def test_same_rune_with_and_without_spikes():
    a, b = Detector().search(REF)
    assert similarity(a.tiles[2].image, b.tiles[5].image) > .95
    assert similarity(a.tiles[2].image, b.tiles[2].image) < .5


def test_nothing_without_panel():
    frame = screen(panel=REF[450:])
    assert Detector().search(frame) == []


def hovered(top=164):
    """The game's gold outline around one row, hiding its spikes."""
    img = REF.copy()
    img[top - 10:top + 3, 73:802] = (120, 215, 250)
    return img


def test_gold_frame_without_spikes_is_not_an_anchor():
    img = REF.copy()
    img[150:164, 190:265] = img[150:164, 270:345]
    assert [(x, y) for _, x, y in Detector._anchors(img)] == [(202, 288)]


@pytest.mark.parametrize("top,y,row", [(164, 250, 0), (284, 360, 1)])
def test_outline_hides_spikes(tmp_path, top, y, row):
    img = hovered(top)
    assert len(Detector._anchors(img)) == 1
    t = Tracker(tmp_path)
    t.detector.search(img)
    t.scan(img, 1)          # never seen without the outline
    carried = t.click(600, y, 1)["carried"]
    assert len(carried) == 1
    assert similarity(t.runes[carried[0]], Detector().search(REF)[row].tiles[2].image) > .95


def test_rows_that_disagree_are_left_alone():
    a, b = Detector().search(REF)
    a.tiles[2].carried, a.tiles[3].carried = False, True
    spare = Detector().search(REF)[0]
    spare.tiles[2].carried = False
    assert slots(Detector._share_slot([a, b, spare])) == [(6, [3]), (6, [2]), (6, [])]


def test_missed_spikes_are_picked_up_later():
    d = Detector()
    old = d.search(REF)
    for r in old:
        r.tiles[2].carried = False
    assert slots(d.scan(REF, old)) == [(6, [2]), (6, [2])]


def test_tooltip_over_the_spiked_rune(tmp_path):
    t = Tracker(tmp_path)
    t.detector.search(REF)
    t.scan(REF, 1)
    covered = REF.copy()
    covered[140:225, 190:330] = 15
    for i in range(20):
        t.scan(covered, 1.2 + i / 5)
    t.click(100, 250, 6)
    assert similarity(t.runes[t.choices[0]["carried"][0]], Detector().search(REF)[0].tiles[2].image) > .95


def other_slot():
    """REF as another remnant would show it: the fourth rune is carried instead of the third."""
    img = REF.copy()
    for top in (155, 275):
        third, fourth = img[top:top + 70, 198:257].copy(), img[top:top + 70, 258:317].copy()
        glyphs = third[19:57, 10:48].copy(), fourth[19:57, 10:48].copy()
        third[19:57, 10:48], fourth[19:57, 10:48] = glyphs[1], glyphs[0]
        img[top:top + 70, 198:257], img[top:top + 70, 258:317] = fourth, third
    return img


def opened(t, panel, now):
    """Opens a remnant some time after another panel was closed."""
    t.scan(np.zeros_like(panel), now - 2)
    t.scan(panel, now)


def known_size(folder, frame=REF):
    t = Tracker(folder)
    t.detector.search(frame)
    return t


def test_other_slot():
    assert slots(Detector().search(other_slot())) == [(6, [3]), (6, [3])]


@pytest.mark.parametrize("restart", [False, True])
def test_changing_an_earlier_remnant(tmp_path, restart):
    ref, short = screen(), screen(panel=SHORT)      # the same size of game
    t = known_size(tmp_path, ref)
    opened(t, ref, 10)
    first = t.click(700, 310, 10)["id"]
    opened(t, short, 20)
    second = t.click(700, 310, 20)["id"]
    if restart:
        t = known_size(tmp_path, ref)
    opened(t, ref, 30)
    changed = t.click(700, 420, 30)
    assert [c["id"] for c in t.choices] == [first, second] and t.choices[0] is changed


def test_place_tells_equal_remnants_apart(tmp_path):
    t = known_size(tmp_path)
    opened(t, REF, 10)
    first = t.click(600, 250, 10)
    opened(t, REF, 20)
    second = t.click(600, 250, 20, {first["id"]})
    assert t.choices == [first, second] and second["elsewhere"] == [first["id"]]
    opened(t, REF, 30)
    t.click(600, 360, 30, {second["id"]})
    assert [c["id"] for c in t.choices] == [first["id"], second["id"]] and t.choices[1] is second


def test_tooltip_over_a_whole_row(tmp_path):
    """Reopened with the first row covered all the time, or only when it is clicked."""
    ref, short = screen(), screen(panel=SHORT)
    covered = ref.copy()
    covered[210:335, 160:910] = 15
    for name, late in (("always", False), ("late", True)):
        t = known_size(tmp_path / name, ref)
        opened(t, ref, 10)
        t.click(700, 310, 10)
        opened(t, ref if late else covered, 200 if late else 30)
        t.scan(covered, 200.2 if late else 30.2)
        assert len(t.rows) == 1
        assert t.click(700, 420, 200.3 if late else 30.3)["remnant"] and len(t.choices) == 1
        opened(t, short, 400)
        t.click(700, 310, 400)
        assert len(t.choices) == 2


def test_same_remnant():
    a, b, c, d = (["Earth", n, "Moon"] for n in ("Fire", "Cold", "Life", "Ward"))

    def same(rows, others, slots=(1,), other_slots=(1,), **more):
        return same_remnant({"remnant": rows, "slots": slots}, {"remnant": others, "slots": other_slots}, **more)

    assert same([a, b], [a, b]) and same([a, b], [a, b], other_slots=()) and same([a, b], [a, b], other_slots=(1, 2))
    assert not same([a, b], [a, b], other_slots=(2,))
    assert same([a, b, c, d], [a, ["Earth", "", "Moon"], c]) and not same([a, b], [a, c], part=True)
    assert not same([a, b], [b]) and same([a, b], [b], part=True) and not same([a, b, c], [b], part=True)
    assert not same([], []) and not same_remnant({}, {"remnant": [a]})


def test_choices(tmp_path):
    t = Tracker(tmp_path)
    t.detector.search(REF)
    blank = np.zeros_like(REF)
    t.scan(REF, 1)
    assert t.click(400, 700, 1) is None
    first = t.click(600, 250, 1)["carried"]
    second = t.click(600, 360, 2)["carried"]         # changed mind, same panel
    assert first != second and len(t.choices) == 1
    t.scan(blank, 3)
    assert t.click(600, 250, 3) is None              # panel closed
    t.scan(REF, 10)
    t.click(600, 250, 10)                            # reopened soon: still a change
    assert [c["carried"] for c in t.choices] == [first]
    t.scan(blank, 11)
    t.scan(REF, 200)
    t.click(600, 360, 200)                           # reopened much later: still a change
    assert [c["carried"] for c in t.choices] == [second]
    t.scan(blank, 201)
    t.scan(other_slot(), 400)
    t.click(600, 250, 400)                           # another remnant with the same combinations
    assert len(t.choices) == 2 and t.choices[0]["carried"] == second
    t.rename(first[0], "Test")
    again = Tracker(tmp_path)
    assert again.choices == t.choices and again.names == {first[0]: "Test"}
    again.remove(again.choices[0]["id"])
    assert len(again.choices) == 1
    again.reset()
    assert again.choices == [] and not list(tmp_path.glob("reward*")) and again.runes


SHORT_SLOTS = [(4, [3])] * 4 + [(3, [])]


@pytest.mark.parametrize("scale,size", [
    (1, (1440, 2560)), (.75, (1080, 1920)), (1.5, (2160, 3840)), (.83, (1440, 2560))])
def test_short_rows(scale, size):
    rows = Detector().search(screen(scale, size, panel=SHORT))
    assert slots(rows) == SHORT_SLOTS and all(r.short for r in rows)


@pytest.mark.parametrize("outline", [None, 0, 1, 2, 3])
def test_clicking_short_rows(tmp_path, outline):
    clean = Detector().search(screen(panel=SHORT))
    panel = SHORT.copy()
    if outline is not None:
        top = 151 + 70 * outline
        panel[top - 10:top + 3, 73:802] = (120, 215, 250)
    frame = screen(panel=panel)
    t = Tracker(tmp_path)
    t.detector.search(frame)
    t.scan(frame, 1)
    for i in range(5):
        for y in (160, 180, 200):
            choice = t.click(100 + 500, 60 + y + 70 * i, 1)
            assert len(choice["carried"]) == (i < 4)
            if i < 4:
                assert similarity(t.runes[choice["carried"][0]], clean[i].tiles[3].image) > .95
            reward = cv2.imread(str(tmp_path / choice["reward"]))
            assert abs(reward.shape[1] - clean[i].reward.shape[1]) < 10
    assert len(t.runes) == 4


@pytest.mark.parametrize("second", [0, 3, 5])      # 3 is right beside the first
@pytest.mark.parametrize("outline", [False, True])
def test_two_carried_runes(tmp_path, second, outline):
    """The spiked frame is copied onto a second rune, near and far."""
    img = REF.copy()
    move = 60 * (second - 2)
    for top in (155, 275):
        frame = REF[top:top + 70, 198:257].copy()
        glyph = img[top + 19:top + 57, 208 + move:246 + move].copy()
        img[top:top + 70, 198 + move:257 + move] = frame
        img[top + 19:top + 57, 208 + move:246 + move] = glyph
    if outline:
        img[154:167, 73:802] = (120, 215, 250)
    t = Tracker(tmp_path)
    t.detector.search(img)
    t.scan(img, 1)
    assert slots(t.rows) == [(6, sorted([2, second]))] * 2
    carried = t.click(600, 250, 1)["carried"]
    clean = Detector().search(REF)[0]
    assert len(carried) == 2
    for rune, slot in zip(carried, sorted([2, second])):
        assert similarity(t.runes[rune], clean.tiles[slot].image) > .95


def test_partly_covered_spikes_keep_both_runes():
    d = Detector()
    old = d.search(REF)
    for r in old:
        r.tiles[4].carried = True
    assert slots(d.scan(REF, old)) == [(6, [2, 4]), (6, [2, 4])]


@pytest.mark.parametrize("scale,size", [(1, (1440, 2560)), (.75, (1080, 1920)), (1.5, (2160, 3840))])
def test_two_carried_runes_from_the_game(tmp_path, scale, size):
    """A real pair of spiked runes, put in place of the first short row."""
    row = cv2.imread(str(Path(__file__).with_name("two.png")))[:66]
    panel = SHORT.copy()
    panel[145:211, 69:69 + row.shape[1]] = row
    frame = screen(scale, size, panel=panel)
    t = Tracker(tmp_path)
    t.detector.search(frame)
    t.scan(frame, 1)
    assert slots(t.rows) == [(5, [3, 4])] + [(4, [3])] * 3 + [(3, [])]
    carried = t.click(100 + 500 * scale, 60 + 180 * scale, 1)["carried"]
    assert len(set(carried)) == 2
    for rune, x in zip(carried, (192, 252)):
        assert similarity(t.runes[rune], row[16:54, x + 6:x + 44]) >= SAME_RUNE


NAMED = cv2.imread(str(Path(__file__).with_name("two.png")))     # Shaun's crop of one row, two of them carried
NAMES = ["Celestial", "Wisdom", "Protective", "Rage", "Bond"]


@pytest.mark.parametrize("scale,size", [(1, (1440, 2560)), (.75, (1080, 1920)), (1.5, (2160, 3840))])
def test_known_runes_are_named(tmp_path, scale, size):
    known = Tracker(tmp_path).known
    read = [[closest(known, t.image) for t in r.tiles] for r in Detector().search(screen(scale, size))]
    assert [read[0][i] for i in (0, 2, 4, 5)] == ["Rage", "Bloodletting", "Time", "Wisdom"]
    assert read[1][5] == "Bloodletting"


@pytest.mark.parametrize("scale,size", [(1, (1440, 2560)), (.75, (1080, 1920)), (1.5, (2160, 3840))])
@pytest.mark.parametrize("down", [0, 1])
def test_long_reward_beside_the_runes(tmp_path, scale, size, down):
    """The letters of "1x The Greatwolf's Rune of Willpower" were taken for more runes."""
    row = cv2.imread(str(Path(__file__).with_name("long.png")))
    panel = SHORT.copy()
    panel[145:145 + row.shape[0], 62:62 + row.shape[1]] = row
    frame = screen(scale, size, at=(100, 60 + down), panel=panel)
    t = Tracker(tmp_path)
    t.detector.search(frame)
    t.scan(frame, 1)
    assert slots(t.rows) == [(5, [2, 4])] + SHORT_SLOTS[1:]
    choice = t.click(100 + 500 * scale, 60 + 180 * scale, 1)
    assert [t.name(r) for r in choice["carried"]] == ["Toxic", "Momentum"]
    assert cv2.imread(str(tmp_path / choice["reward"])).shape[1] > 410     # the text is 411 wide


def test_known_runes_differ():
    known = load_known()
    assert len(known) >= 8
    assert all(similarity(known[a], known[b]) < .6 for a in known for b in known if a < b)


def test_typed_name_wins_over_the_recognized_one(tmp_path):
    t = Tracker(tmp_path)
    rune = t._identify(cut(NAMED, 5)[4])
    assert t.name(rune) == "Bond"
    t.rename(rune, "Mine")
    assert Tracker(tmp_path).name(rune) == "Mine"
    t.rename(rune, "")
    assert Tracker(tmp_path).name(rune) == "Bond"        # also for runes saved earlier


def test_learning_a_row(tmp_path):
    assert learn(NAMED, NAMES, tmp_path) == NAMES
    assert learn(NAMED, [n.lower() for n in NAMES], tmp_path) == []
    for wrong in (NAMES[:4], NAMES[1:], NAMES + ["Extra"], NAMES[::-1], ["New"] + NAMES[1:]):
        with pytest.raises(ValueError):
            learn(NAMED, wrong, tmp_path)
    assert sorted(p.stem for p in tmp_path.glob("*.png")) == sorted(NAMES)


@pytest.mark.parametrize("scale,size", [(1, (1440, 2560)), (.75, (1080, 1920)), (1.5, (2160, 3840))])
def test_carried_runes_are_named(tmp_path, scale, size):
    """Real spiked frames on the first and fifth rune; the first also has blue corners."""
    row = cv2.imread(str(Path(__file__).with_name("six.png")))[6:72, :376]
    panel = SHORT.copy()
    panel[145:211, 65:65 + row.shape[1]] = row
    frame = screen(scale, size, panel=panel)
    t = Tracker(tmp_path)
    t.detector.search(frame)
    t.scan(frame, 1)
    assert slots(t.rows)[0] == (6, [0, 4])
    assert [closest(t.known, r.image) for r in t.rows[0].tiles] == [
        "Celestial", "Soul", "Bloodletting", "Rage", "Sky", "Tempest"]
    carried = t.click(100 + 500 * scale, 60 + 180 * scale, 1)["carried"]
    assert [t.name(r) for r in carried] == ["Celestial", "Sky"]


def test_cutting_a_crop_with_room_above():
    """The dark gap above this row once passed for the tiles' top border."""
    row = cv2.imread(str(Path(__file__).with_name("rebirth.png")))
    known = load_known()
    assert [closest(known, image) for image in cut(row, 5)] == ["Celestial", "Time", "Rage", "Bloodletting", "Rebirth"]


def test_every_rune_in_the_screenshots_has_a_name():
    known = load_known()
    named = [[closest(known, t.image) for t in r.tiles] for f in (REF, SHORT) for r in Detector().search(f)]
    assert named == [
        ["Rage", "Vision", "Bloodletting", "Moon", "Time", "Wisdom"],
        ["Oath", "Cyclonic", "Momentum", "Moon", "Opulent", "Bloodletting"],
        ["Earth", "Adaptive", "Moon", "Opulent"],
        ["Earth", "Cyclonic", "Fire", "Moon"],
        ["Earth", "Cyclonic", "Cold", "Life"],
        ["Earth", "Electrocuting", "Cold", "Volcanic"],
        ["Earth", "Ward", "Stone"]]


def soul_panel():
    """Shaun's row where Soul stayed unnamed: spiked frames on Adaptive and Soul."""
    row = cv2.imread(str(Path(__file__).with_name("soul.png")))
    panel = SHORT.copy()
    panel[145:145 + row.shape[0], 75:75 + row.shape[1]] = row
    return panel


@pytest.mark.parametrize("wrong", [.97, .98, 1.02, 1.03])
@pytest.mark.parametrize("scale,size", [(1, (1440, 2560)), (.625, (900, 1600))])
def test_size_is_measured_again(tmp_path, scale, size, wrong):
    """A size a few percent off still finds the rows, but cuts out Soul beside its middle."""
    frame = screen(scale, size, panel=soul_panel())
    t = Tracker(tmp_path)
    t.detector.ratio = 50 / 1440 * wrong
    for i in range(3):
        t.scan(frame, 1 + i / 5)
    assert abs(t.detector.ratio / (50 / 1440) - 1) < .012
    carried = t.click(100 + 500 * scale, 60 + 180 * scale, 2)["carried"]
    assert [t.name(r) for r in carried] == ["Adaptive", "Soul"]


def test_rune_saved_from_a_poor_picture_gets_its_name_later(tmp_path):
    t = Tracker(tmp_path)
    soul = t.known["Soul"]
    poor = t._identify(np.roll(soul, 5, axis=1))
    assert t.name(poor) is None
    assert t._identify(np.roll(soul, 3, axis=1)) == poor and t.name(poor) == "Soul"


def alone_panel():
    """A Remnant that stands alone: no rune has spikes, only the Remnant's own has a blue frame."""
    rows = cv2.imread(str(Path(__file__).with_name("alone.png")))
    panel = SHORT.copy()
    panel[146:146 + rows.shape[0], 71:71 + rows.shape[1]] = rows
    return panel


@pytest.mark.parametrize("scale,size", [
    (1, (1440, 2560)), (.75, (1080, 1920)), (1.5, (2160, 3840)), (1.17, (1440, 2560)), (.625, (900, 1600))])
def test_remnant_that_stands_alone(tmp_path, scale, size):
    frame = screen(scale, size, panel=alone_panel())
    t = Tracker(tmp_path)
    for i in range(130):                # as in the game, one size at a time
        t.scan(frame, 1 + i / 5)
        if t.rows and t.detector._sure:
            break
    assert slots(t.rows) == [(5, [])] * 5 and all(r.short for r in t.rows)
    t.read_loot()
    assert [r.loot for r in t.rows] == [f"1x Warding Rune of {n}" for n in (
        "Hollowing", "Bodyguards", "Equinox", "Obsession", "Armature")]
    choice = t.click(100 + 500 * scale, 60 + 320 * scale, 30)
    assert choice["carried"] == [] and choice["loot"] == "1x Warding Rune of Equinox"
    assert choice["runes"] == ["Ward", "Tempest", "Protective", "Stone", "Bloodletting"]
    assert t.unwanted(choice) == ["Bloodletting"]


def test_blue_frames_only_count_without_spikes():
    spiked, own = Detector._all_anchors(SHORT)
    assert spiked and not own and len(Detector._own_anchors(SHORT)) == 5
