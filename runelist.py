"""Every rune, in the order the need/have table shows them."""

FIRST = ["Opulent", "Power", "Death", "Bond", "Oath", "Time", "Rebirth"]
OTHER_PURPLE = ["Life", "Soul"]
REST = ["Adaptive", "Arcane", "Bloodletting", "Celestial", "Cold", "Cyclonic", "Earth", "Electrocuting",
        "Fire", "Lightning", "Momentum", "Moon", "Prismatic", "Protective", "Rage", "Sky", "Stone",
        "Tempest", "Tidal", "Toxic", "Vision", "Volcanic", "Ward", "Wisdom"]
GROUPS = [FIRST, OTHER_PURPLE, REST]
WARN = {"Bloodletting"}       # picking a combination with one of these gives a warning, until others are chosen
PURPLE = {"Power", "Death", "Bond", "Oath", "Time", *OTHER_PURPLE}

_LISTED = {name.casefold(): name for group in GROUPS for name in group}
NAMES = set(_LISTED.values())


def listed(name):
    """The list's spelling of a rune name: "bond" and "Bond Rune" are both "Bond"."""
    return _LISTED.get(name.strip().casefold().removesuffix(" rune"), name.strip())
