#!/usr/bin/env bash
# Fly all 10 UAV-ARES test flights in ArduPlane SITL, one fresh simulator per flight.
#   ./run_all.sh                     # all flights into ~/ares_flights
#   ./run_all.sh tf08_attack_jump_wind    # only the named flights
# Env: ARDUPILOT (default ~/ardupilot), OUT (default ~/ares_flights). Each flight's start location is in flights.py.
# Simulation only: SITL runs on this machine and fly.py connects to 127.0.0.1.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
ARDUPILOT="${ARDUPILOT:-$HOME/ardupilot}"
[ -f "$ARDUPILOT/Tools/autotest/sim_vehicle.py" ] || [ ! -f "$ARDUPILOT/ardupilot/Tools/autotest/sim_vehicle.py" ] || ARDUPILOT="$ARDUPILOT/ardupilot"
OUT="${OUT:-$HOME/ares_flights}"
SIMV="$ARDUPILOT/Tools/autotest/sim_vehicle.py"
[ -x "$SIMV" ] || [ -f "$SIMV" ] || { echo "sim_vehicle.py not found at $SIMV (set ARDUPILOT=...)"; exit 1; }
python3 -c "import pymavlink" 2>/dev/null || { echo "pymavlink missing: pip3 install --user pymavlink"; exit 1; }
mkdir -p "$OUT/sim_logs"

if [ $# -gt 0 ]; then FLIGHTS="$*"; else
  FLIGHTS="$(cd "$HERE" && python3 -c 'import flights; print(" ".join(f["name"] for f in flights.FLIGHTS))')"
fi

stop_sim() {
  [ -n "${SIM_PGID:-}" ] && kill -TERM -- "-$SIM_PGID" 2>/dev/null
  sleep 3
  pkill -f 'build/sitl/bin/arduplane' 2>/dev/null
  SIM_PGID=""
}
trap 'stop_sim; exit 130' INT TERM

# Never rebuild if SITL is already built (the VM disk is nearly full); otherwise build once.
if [ -x "$ARDUPILOT/build/sitl/bin/arduplane" ]; then REBUILD="-N"; else REBUILD=""; fi
FAILED=""
for F in $FLIGHTS; do
  echo "################ $F  ($(date +%H:%M:%S))"
  pkill -f 'build/sitl/bin/arduplane' 2>/dev/null; sleep 1
  LOC="$(cd "$HERE" && python3 -c "import flights,sys; print(next(f.get('location','CMAC') for f in flights.FLIGHTS if f['name']==sys.argv[1]))" "$F")" \
    || { echo "unknown flight $F"; FAILED="$FAILED $F"; continue; }
  case "$LOC" in *,*) LOCARG="--custom-location=$LOC" ;; *) LOCARG="-L $LOC" ;; esac
  ( cd "$ARDUPILOT" && exec setsid python3 "$SIMV" -v ArduPlane -w $REBUILD --no-mavproxy \
        --speedup 1 $LOCARG > "$OUT/sim_logs/$F.sim.log" 2>&1 ) &
  sleep 1
  SIM_PGID="$(ps -o pgid= -p $! 2>/dev/null | tr -d ' ')"
  [ -z "$SIM_PGID" ] && SIM_PGID="$!"
  # wait for SITL to listen on TCP 5760 (first build can take several minutes)
  for i in $(seq 1 600); do
    ss -ltn 2>/dev/null | grep -q ':5760 ' && break   # listening check only: no connection made
    sleep 1
  done
  ( cd "$HERE" && python3 fly.py --flight "$F" --out "$OUT" ) || FAILED="$FAILED $F"
  stop_sim
  # SITL's own dataflash logs (~30 MB a flight) are not part of the dataset: delete
  # only the ones this flight created, so earlier logs stay.
  find "$ARDUPILOT/logs" -name '*.BIN' -newer "$OUT/sim_logs/$F.sim.log" -delete 2>/dev/null
  REBUILD="-N"
done

echo
echo "Done. Recordings and truth files in $OUT"
[ -n "$FAILED" ] && echo "FAILED:$FAILED  (see $OUT/sim_logs/ and the output above)"
ls -1 "$OUT"/*.truth.json 2>/dev/null | wc -l | xargs echo "truth files:"
