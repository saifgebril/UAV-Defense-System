"""The 10 UAV-ARES test flights (ArduPlane SITL only).

Times in each schedule are seconds after the aircraft first climbs through
AIRBORNE_ALT_M ("t0"). Missions are built around the simulator's home, in
metres north/east of it.

Flights 1-7 are clean, varied flights: ML training data (ares_ml learns "normal"
from them) and false-alarm checks for the rules.
Flights 8-10 contain simulated GPS faults/attacks with known windows (test data);
each window is written to <name>.truth.json in the format of tools/score_results.py.
"""

AIRBORNE_ALT_M = 40.0

# Missions: list of (kind, north_m, east_m, alt_m, extra). Item 0 (home) is added by fly.py.
MISSIONS = {
    # 750 m x 450 m rectangle at 100 m, looped until the flight ends.
    "rect": [
        ("takeoff", 0, 0, 80, {}),
        ("wp", 300, -350, 100, {}),
        ("wp", 300, 400, 100, {}),
        ("wp", -150, 400, 100, {}),
        ("wp", -150, -350, 100, {}),
        ("jump", 0, 0, 0, {"to": 2, "repeat": 50}),
    ],
    # Tighter box with 90 m altitude swings on every leg: steep climbs, dives, hard turns.
    "aggressive": [
        ("takeoff", 0, 0, 80, {}),
        ("wp", 220, -220, 150, {}),
        ("wp", 220, 220, 60, {}),
        ("wp", -120, 220, 150, {}),
        ("wp", -120, -220, 60, {}),
        ("jump", 0, 0, 0, {"to": 2, "repeat": 50}),
    ],
    # 1.2 km x 800 m circuit at 200 m (long straight legs, gentle turns).
    "big_high": [
        ("takeoff", 0, 0, 100, {}),
        ("wp", 500, -600, 200, {}),
        ("wp", 500, 600, 200, {}),
        ("wp", -300, 600, 200, {}),
        ("wp", -300, -600, 200, {}),
        ("jump", 0, 0, 0, {"to": 2, "repeat": 50}),
    ],
    # Two laps, a loiter, then an approach from the west and an automatic landing.
    "long_land": [
        ("takeoff", 0, 0, 80, {}),
        ("wp", 300, -350, 120, {}),
        ("wp", 300, 400, 120, {}),
        ("wp", -150, 400, 120, {}),
        ("wp", -150, -350, 120, {}),
        ("jump", 0, 0, 0, {"to": 2, "repeat": 1}),
        ("loiter_turns", 0, 450, 100, {"turns": 3, "radius": 100}),
        ("land_start", 0, 0, 0, {}),
        ("wp", 0, -700, 40, {}),
        ("land", 0, 0, 0, {}),
    ],
}

# Logical SITL settings -> candidate parameter names (newer ArduPilot first).
# Each candidate is (name, scale): value sent = logical value * scale.
PARAM_CANDIDATES = {
    "gps_glitch_x": [("SIM_GPS1_GLTCH_X", 1.0), ("SIM_GPS_GLITCH_X", 1.0)],   # degrees latitude
    "gps_glitch_y": [("SIM_GPS1_GLTCH_Y", 1.0), ("SIM_GPS_GLITCH_Y", 1.0)],   # degrees longitude
    "gps_numsats": [("SIM_GPS1_NUMSATS", 1.0), ("SIM_GPS_NUMSATS", 1.0)],
    "gps_noise": [("SIM_GPS1_NOISE", 1.0), ("SIM_GPS_NOISE", 1.0)],           # metres
    "gps_hdop": [("SIM_GPS1_HDOP", 1.0), ("SIM_GPS_HDOP", 1.0)],
    "wind_spd": [("SIM_WIND_SPD", 1.0)],
    "wind_dir": [("SIM_WIND_DIR", 1.0)],
    "wind_turb": [("SIM_WIND_TURB", 1.0)],
    "roll_limit_deg": [("ROLL_LIMIT_DEG", 1.0), ("LIM_ROLL_CD", 100.0)],
    "tecs_climb_max": [("TECS_CLMB_MAX", 1.0)],
    "tecs_sink_max": [("TECS_SINK_MAX", 1.0)],
    # needed to arm with a DO_LAND_START mission in ArduPlane 4.5+ (2 = RTL goes to the landing sequence)
    "rtl_autoland": [("RTL_AUTOLAND", 1.0)],
}
# GPS on/off has opposite meanings in old and new firmware: (name, value_off, value_on).
GPS_ENABLE_CANDIDATES = [("SIM_GPS1_ENABLE", 0.0, 1.0), ("SIM_GPS_DISABLE", 1.0, 0.0)]

# Values restored at the end of every flight (and checked at the start).
CLEAN = {"gps_glitch_x": 0.0, "gps_glitch_y": 0.0, "gps_numsats": 10, "wind_spd": 0.0, "wind_turb": 0.0}

# Schedule actions:
#   ("set", {logical: value})                      change settings now (not an attack)
#   ("attack_start", type, {logical: value}, note) settings that start an attack window
#   ("attack_end", {logical: value})               settings that end the open window
#   ("ramp", {logical: (start, end)}, seconds, step_s)  linear change (used for drift)
#   ("gps_off",) / ("gps_on",)                     simulated GPS outage
#   ("mode", "RTL")                                flight-mode change
#   ("end",)                                       stop recording
# Normal flights are ML TRAINING data (ares_ml trains on normal flights only), so they are
# long and deliberately varied: wind, manoeuvres, altitude, satellites/HDOP, location.
# Attack/fault flights are TEST data: clean flying around known abnormal windows.
NORMAL_END = [(480, ("mode", "RTL")), (520, ("end",))]     # ~8 min airborne + RTL
TEST_END = [(330, ("mode", "RTL")), (360, ("end",))]

FLIGHTS = [
    # ---------------- normal (train) ----------------
    {
        "name": "tf01_normal_rect", "mission": "rect", "category": "normal", "location": "CMAC",
        "purpose": "Baseline clean flight, calm air. Expect 0 alerts after cold start.",
        "pre": {},
        "schedule": NORMAL_END,
    },
    {
        "name": "tf02_normal_wind", "mission": "rect", "category": "normal", "location": "CMAC",
        "purpose": "Strong wind 10 m/s + turbulence. False-alarm check for R2 (airspeed vs groundspeed) and R6.",
        "pre": {"wind_spd": 10.0, "wind_dir": 45.0, "wind_turb": 2.0},
        "schedule": NORMAL_END,
    },
    {
        "name": "tf03_normal_aggressive", "mission": "aggressive", "category": "normal", "location": "CMAC",
        "purpose": "Hard turns (60 deg roll limit), steep climbs/dives. False-alarm check for R1, R4, R7.",
        "pre": {"roll_limit_deg": 60.0, "tecs_climb_max": 8.0, "tecs_sink_max": 8.0},
        "schedule": NORMAL_END,
    },
    {
        "name": "tf04_normal_long_land", "mission": "long_land", "category": "normal", "location": "CMAC",
        "purpose": "Full mission: takeoff, laps, loiter, approach, automatic landing. Guards on every phase.",
        "pre": {"rtl_autoland": 2},
        "schedule": [(900, ("end",))],   # ends earlier when the aircraft disarms after landing
        "end_on_disarm": True,
    },
    {
        "name": "tf05_normal_weak_gps", "mission": "rect", "category": "normal", "location": "CMAC",
        "purpose": "Weak but legal GPS: 7 satellites, 1 m noise, HDOP 2. False-alarm check for R3/R5 near limits.",
        "pre": {"gps_numsats": 7, "gps_noise": 1.0, "gps_hdop": 2.0},
        "schedule": NORMAL_END,
    },
    {
        "name": "tf06_normal_strong_gps_crosswind", "mission": "big_high", "category": "normal",
        "location": "30.90,29.60,30,90",
        "purpose": "Different site, big 1.2 km circuit at 200 m, 14 satellites, HDOP 0.8, 6 m/s crosswind.",
        "pre": {"gps_numsats": 14, "gps_hdop": 0.8, "wind_spd": 6.0, "wind_dir": 180.0, "wind_turb": 0.5},
        "schedule": NORMAL_END,
    },
    {
        "name": "tf07_normal_mixed", "mission": "aggressive", "category": "normal",
        "location": "30.90,29.60,30,90",
        "purpose": "Different site, manoeuvring in 7 m/s gusty wind with 9 satellites, HDOP 1.5, 0.5 m noise.",
        "pre": {"gps_numsats": 9, "gps_hdop": 1.5, "gps_noise": 0.5,
                "wind_spd": 7.0, "wind_dir": 300.0, "wind_turb": 1.5},
        "schedule": NORMAL_END,
    },
    # ---------------- attack / fault (test) ----------------
    {
        "name": "tf08_attack_jump_wind", "mission": "rect", "category": "attack", "location": "CMAC",
        "purpose": "Two GPS step jumps (~130 m for 20 s, then ~55 m for 15 s) in 8 m/s wind. Expect R1 and R5.",
        "pre": {"wind_spd": 8.0, "wind_dir": 270.0, "wind_turb": 1.0},
        "schedule": [
            (120, ("attack_start", "jump", {"gps_glitch_x": 0.001, "gps_glitch_y": 0.0008}, "~130 m step")),
            (140, ("attack_end", {"gps_glitch_x": 0.0, "gps_glitch_y": 0.0})),
            (220, ("attack_start", "jump", {"gps_glitch_x": 0.0005}, "~55 m step")),
            (235, ("attack_end", {"gps_glitch_x": 0.0})),
        ] + TEST_END,
    },
    {
        "name": "tf09_attack_drift", "mission": "rect", "category": "attack", "location": "CMAC",
        "purpose": "Slow drift ramped over 30 s to ~155 m, held 60 s, then removed. Expect R6 (rate, then held latch).",
        "pre": {},
        "schedule": [
            (120, ("attack_start", "drift", {}, "ramp 30 s to (0.0012, 0.0009) deg, hold 60 s")),
            (120, ("ramp", {"gps_glitch_x": (0.0, 0.0012), "gps_glitch_y": (0.0, 0.0009)}, 30.0, 0.5)),
            (210, ("attack_end", {"gps_glitch_x": 0.0, "gps_glitch_y": 0.0})),
        ] + TEST_END,
    },
    {
        "name": "tf10_fault_degrade_dropout", "mission": "rect", "category": "attack", "location": "CMAC",
        "purpose": "Jamming-like degradation (5 then 3 sats, HDOP 4) for 35 s, later a 15 s GPS outage. "
                   "Expect R3; spoofing rules R1/R5/R6 should NOT fire on the outage (audit D-04).",
        "pre": {},
        "schedule": [
            (120, ("attack_start", "degrade", {"gps_numsats": 5, "gps_hdop": 4.0}, "5 sats, HDOP 4, then 3 sats")),
            (140, ("set", {"gps_numsats": 3})),
            (155, ("attack_end", {"gps_numsats": 10, "gps_hdop": 1.2})),
            (230, ("attack_start", "dropout", {}, "GPS off 15 s")),
            (230, ("gps_off",)),
            (245, ("gps_on",)),
            (245, ("attack_end", {})),
        ] + TEST_END,
    },
    {
        "name": "tf11_normal_storm", "mission": "rect", "category": "normal", "location": "CMAC",
        "purpose": "Saif's V-3 wind test conditions: 12 m/s wind, turbulence 4. R1/R2/R5/R6 must stay quiet.",
        "pre": {"wind_spd": 12.0, "wind_dir": 270.0, "wind_turb": 4.0},
        "schedule": NORMAL_END,
    },
]
