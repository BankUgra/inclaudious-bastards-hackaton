"""All assumptions and sweep values live here. Judges should be able to read this file.

Every number marked ASSUMPTION is invented: the real value is not public.
Report results across the sweeps, never at a single point.
"""

# --- seeds ---------------------------------------------------------------
SEEDS_TUNE = list(range(0, 10))      # use these while developing/tuning
SEEDS_TEST = list(range(100, 120))   # HIDDEN: do not run until the policy is frozen (2:00)

# --- capacity assumptions (sweep these) ----------------------------------
BAY_MULTIPLIER = 1.5     # ASSUMPTION: bays = regulatory minimum x this.  Sweep 1, 1.5, 2
ICU_OCCUPANCY = 0.80     # ASSUMPTION: share of ICU beds already taken.  Sweep 0.7, 0.8, 0.9
N_AMBULANCES = 80        # ASSUMPTION: official fleet figure is doubtful.  Sweep 40, 80, 120

# --- ED service model (all ASSUMPTIONS) -----------------------------------
SERVICE_MIN = {"red": 45, "yellow": 30, "green": 20}   # mean treatment minutes
SERVICE_SIGMA = 0.5                                     # lognormal sigma
ICU_NEED_PROB = 0.5      # share of red patients who need an ICU bed afterwards
ICU_STAY_MIN = 480       # mean ICU stay (minutes)
WALKIN_SHARE = 0.5       # share of ref_annual_visits that arrive on their own
WALKIN_TRIAGE_MIX = {"red": 0.03, "yellow": 0.22, "green": 0.75}

# --- ambulance side (all ASSUMPTIONS) -------------------------------------
AMB_INCIDENTS_PER_HOUR = 20
AMB_TRIAGE_MIX = {"red": 0.15, "yellow": 0.35, "green": 0.50}
CHILD_SHARE = 0.10
ON_SCENE_MIN = 10
HANDOVER_MIN = 10

# --- travel fallback (used until the OSMnx graph is wired in) --------------
DRIVE_SPEED_KMH = 30
ROAD_FACTOR = 1.4        # road distance = straight line x this

# --- simulation -----------------------------------------------------------
SIM_HORIZON_MIN = 720    # 12 hours
TARGET_MIN = {"red": 60, "yellow": 120}   # minutes from incident to start of treatment

# --- scenarios ------------------------------------------------------------
CITY_CENTER = (47.0105, 28.8638)
MASS_CASUALTY_N = 40
MASS_CASUALTY_START_MIN = 120
MASS_CASUALTY_WINDOW_MIN = 20
REFUGEE_LOAD_MULT = 1.6            # extra walk-in load at the hospitals below
REFUGEE_AMB_MULT = 1.3             # ambulance incident rate multiplier
REFUGEE_HOSPITALS = [1, 2, 5]      # hospital ids (see data CSV)
