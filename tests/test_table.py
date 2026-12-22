from test_overlay import NAMED      # also makes the tracker's modules importable
from learn import cut
from runelist import GROUPS, PURPLE
from tracker import Tracker, load_known


def test_table_order():
    names = [n for g in GROUPS for n in g]
    assert names[:7] == ["Opulent", "Power", "Death", "Bond", "Oath", "Time", "Rebirth"]
    assert len(names) == len(set(names)) == 33 and set(load_known()) == set(names)
    rest = names[7:]
    assert [n in PURPLE for n in rest] == sorted((n in PURPLE for n in rest), reverse=True)


def test_need_and_have(tmp_path):
    t = Tracker(tmp_path)
    groups, unnamed = t.need_have()
    assert not unnamed and all(n == 0 for g in groups for _, n in g)
    bond, rage = (t._identify(cut(NAMED, 5)[i]) for i in (4, 3))
    t.names.update(typed="oath rune", other="Mystery")
    t.choices = [{"id": str(i), "carried": c, "reward": "none.png"} for i, c in enumerate(([bond, rage], [bond], [], ["typed"], ["other"], ["new"]))]
    groups, unnamed = t.need_have()
    assert {k: n for g in groups for k, n in g if n} == {"Bond": 2, "Rage": 1, "Oath": 1, "Mystery": 1}
    assert groups[-1] == [("Mystery", 1)] and unnamed == 1
    t.names["other"] = ""           # a cleared name counts as no name
    assert t.need_have()[1] == 2
    t.reset()
    assert all(n == 0 for g in t.need_have()[0] for _, n in g)
