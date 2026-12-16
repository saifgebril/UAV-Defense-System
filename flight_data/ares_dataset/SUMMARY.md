# UAV-ARES test-flight dataset

Simulation only (ArduPlane SITL). `train` = normal flights for the ML; `test` = flights with attack/fault windows.

| flight | split | airborne s | rows | satellites | attacks | problems |
|---|---|---|---|---|---|---|
| tf01_normal_rect | train | 524.3 | 2691 | [10] | - | - |
| tf02_normal_wind | train | 523.8 | 2690 | [10] | - | - |
| tf03_normal_aggressive | train | 524.2 | 2691 | [10] | - | - |
| tf04_normal_long_land | train | 467.5 | 2493 | [10] | - | - |
| tf05_normal_weak_gps | train | 524.2 | 2691 | [7] | - | - |
| tf06_normal_strong_gps_crosswind | train | 524.0 | 2694 | [14] | - | - |
| tf07_normal_mixed | train | 523.9 | 2692 | [9] | - | - |
| tf08_attack_jump_wind | test | 364.0 | 1900 | [10] | jump 152.39-172.38 s, jump 252.38-267.37 s | - |
| tf09_attack_drift | test | 364.3 | 1900 | [10] | drift 152.29-242.34 s | - |
| tf10_fault_degrade_dropout | test | 349.1 | 1826 | [3, 5, 10] | degrade 152.32-187.31 s, dropout 262.29-277.35 s | - |
| tf11_normal_storm | train | 523.0 | 2687 | [10] | - | - |

Normal (train) airborne time: 68.9 min.

Note: telemetry_reader drops rows whose GPS fix is below 3D, so GPS outages appear as gaps in the CSV;
the .tlog files keep every message.
