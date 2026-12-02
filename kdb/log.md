# Log

One entry per ingest, newest first.

## 2026-12-02

- judge: wrote [Evaluation practice-30000: pick then place, seed 30000](evaluations/practice-30000.md): success rate 0.906 over 512 episodes.

## 2026-11-29

- Ingested `/documents/ar4-manual.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 7 new quantities on links/base.md, links/link-1.md, links/link-2.md, links/link-3.md, links/link-4.md, links/link-5.md, links/link-6.md.

- Ingested `/documents/gripper-step-measurements.csv` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 12 new quantities on grippers/gripper.md.

- Derived 0 quantities with twinagent derive.
  - J1 effort limit 15.6 N m is set by the motor (vs the gearbox 20 N m)
  - J2 effort limit 25 N m is set by the gearbox (vs the motor 51 N m)
  - J3 effort limit 10 N m is set by the gearbox (vs the motor 19.5 N m)
  - J4 effort limit 6.27 N m is set by the motor (vs the gearbox 11.2 N m)
  - J5 effort limit 4.33 N m is set by the motor
  - J6 effort limit 2.5 N m is set by the motor (vs the gearbox 8.5 N m)

- Ingested `/documents/ar4-dh.xlsm` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 8 new quantities on joints/j4.md, joints/j5.md.

- Ingested `/documents/motor-j6.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 1 new quantities on gearboxes/j6.md.

- Ingested `/documents/motor-j4.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 1 new quantities on gearboxes/j4.md.

- Dropped `gearboxes/j6.md` max_permissible_torque = 5.0 N m: read from J1's datasheet by mistake

- Dropped `gearboxes/j5.md` max_permissible_torque = 5.0 N m: read from J1's datasheet by mistake

- Dropped `gearboxes/j4.md` max_permissible_torque = 5.0 N m: read from J1's datasheet by mistake

- Derived 3 quantities with twinagent derive: joints/j1.md#effort_limit = 15.6 N m; joints/j4.md#effort_limit = 6.272 N m; joints/j5.md#effort_limit = 4.32833 N m
  - J1 effort limit 15.6 N m is set by the motor (vs the gearbox 20 N m)
  - J2 effort limit 25 N m is set by the gearbox (vs the motor 51 N m)
  - J3 effort limit 10 N m is set by the gearbox (vs the motor 19.5 N m)
  - J4 effort limit 6.27 N m is set by the motor (vs the gearbox 14 N m)
  - J5 effort limit 4.33 N m is set by the motor (vs the gearbox 5 N m)
  - J6 effort limit 2.5 N m is set by the motor (vs the gearbox 5 N m)

- Ingested `/documents/ar4-dh.xlsm` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 0 new quantities, no pages changed.

- Ingested `/documents/motor-j6-ocr.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 1 new quantities on motors/j6.md.
  - Clash: gearboxes/j6.md max_permissible_torque: kept 5.0 N m, /documents/motor-j6-ocr.pdf gives 8.5 N m (motor-j6-ocr-p1-t-2)

- Ingested `/documents/motor-j6.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 2 new quantities on motors/j6.md.
  - Clash: gearboxes/j6.md max_permissible_torque: kept 5.0 N m, /documents/motor-j6.pdf gives 8.5 N m (motor-j6-p1-t-2)

- Ingested `/documents/motor-j4.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 2 new quantities on motors/j4.md.

- Ingested `/documents/motor-j1.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 6 new quantities on motors/j1.md, gearboxes/j1.md, gearboxes/j4.md, gearboxes/j5.md, gearboxes/j6.md.

- Ingested `/documents/ar4-motors.xlsx` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 11 new quantities on gearboxes/j1.md, gearboxes/j2.md, gearboxes/j3.md, gearboxes/j4.md, gearboxes/j5.md, gearboxes/j6.md.

- Ingested `/documents/ar4-manual.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 7 new quantities on links/base.md, links/link-1.md, links/link-2.md, links/link-3.md, links/link-4.md, links/link-5.md, links/link-6.md.

- Derived 8 quantities with twinagent derive: joints/j1.md#effort_limit = 15.6 N m; joints/j2.md#effort_limit = 25 N m; joints/j3.md#effort_limit = 10 N m; joints/j4.md#effort_limit = 6.272 N m; joints/j5.md#effort_limit = 4.32833 N m; joints/j6.md#effort_limit = 2.5 N m; grippers/gripper.md#jaw_force = 52.4172 N; grippers/gripper.md#jaw_speed = 0.15 m/s
  - J1 effort limit 15.6 N m is set by the motor (vs the gearbox 20 N m)
  - J2 effort limit 25 N m is set by the gearbox (vs the motor 51 N m)
  - J3 effort limit 10 N m is set by the gearbox (vs the motor 19.5 N m)
  - J4 effort limit 6.27 N m is set by the motor (vs the gearbox 11.2 N m)
  - J5 effort limit 4.33 N m is set by the motor
  - J6 effort limit 2.5 N m is set by the motor (vs the gearbox 8.5 N m)

- Ingested `/documents/petg.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 1 new quantities on materials/petg.md.

- Ingested `/documents/aluminum-6061.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 1 new quantities on materials/aluminum.md.

- Ingested `/documents/servo-ds3225.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 2 new quantities on motors/gripper-servo.md.
  - Clash: motors/gripper-servo.md seconds_per_60deg: kept 0.16 s, /documents/servo-ds3225.pdf gives 0.14 s (servo-ds3225-p2-t-2)
  - Clash: motors/gripper-servo.md stall_torque: kept 24.5 kg cm, /documents/servo-ds3225.pdf gives 28.0 kg cm (servo-ds3225-p2-t-4)

- Ingested `/documents/motor-j6-ocr.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 0 new quantities, no pages changed.
  - Clash: motors/j6.md holding_torque: kept 0.125 N m, /documents/motor-j6-ocr.pdf gives 1.0 A (motor-j6-ocr-p1-t)

- Ingested `/documents/motor-j6.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 4 new quantities on motors/j6.md, gearboxes/j6.md.

- Ingested `/documents/motor-j5.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 2 new quantities on motors/j5.md.

- Ingested `/documents/motor-j4.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 3 new quantities on motors/j4.md, gearboxes/j4.md.

- Ingested `/documents/motor-j3.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 3 new quantities on motors/j3.md, gearboxes/j3.md.

- Ingested `/documents/motor-j2.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 3 new quantities on motors/j2.md, gearboxes/j2.md.

- Ingested `/documents/motor-j1.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 3 new quantities on motors/j1.md, gearboxes/j1.md.

- Derived 0 quantities with twinagent derive.
  - Not derived: joints/j1.md#effort_limit: needs motors/j1.md#holding_torque, gearboxes/j1.md#max_permissible_torque
  - Not derived: joints/j2.md#effort_limit: needs motors/j2.md#holding_torque, gearboxes/j2.md#max_permissible_torque
  - Not derived: joints/j3.md#effort_limit: needs motors/j3.md#holding_torque, gearboxes/j3.md#max_permissible_torque
  - Not derived: joints/j4.md#effort_limit: needs motors/j4.md#holding_torque, gearboxes/j4.md#max_permissible_torque
  - Not derived: joints/j5.md#effort_limit: needs motors/j5.md#holding_torque, gearboxes/j5.md#max_permissible_torque
  - Not derived: joints/j6.md#effort_limit: needs motors/j6.md#holding_torque, gearboxes/j6.md#max_permissible_torque
  - Not derived: grippers/gripper.md#jaw_force: needs grippers/gripper.md#jaw_stroke, #servo_open_angle and motors/gripper-servo.md#stall_torque
  - Not derived: grippers/gripper.md#jaw_speed: needs grippers/gripper.md#jaw_stroke, #servo_open_angle and motors/gripper-servo.md#seconds_per_60deg

- Ingested `/documents/petg.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 0 new quantities, no pages changed.

- Ingested `/documents/servo-ds3225.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 0 new quantities, no pages changed.

- Ingested `/documents/motor-j6-ocr.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 0 new quantities, no pages changed.

- Ingested `/documents/motor-j6.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 0 new quantities, no pages changed.

- Ingested `/documents/motor-j5.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 0 new quantities, no pages changed.

- Ingested `/documents/motor-j4.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 0 new quantities, no pages changed.

- Ingested `/documents/motor-j3.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 0 new quantities, no pages changed.

- Ingested `/documents/motor-j2.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 0 new quantities, no pages changed.

- Ingested `/documents/gripper-driver-values.csv` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 2 new quantities on grippers/gripper.md.

- Ingested `/documents/ar4-manual.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 1 new quantities on grippers/gripper.md.

- Ingested `/documents/ar4-dh.xlsm` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 8 new quantities on joints/j2.md, joints/j3.md.

- Derived 0 quantities with twinagent derive.
  - Not derived: joints/j1.md#effort_limit: needs motors/j1.md#holding_torque, gearboxes/j1.md#max_permissible_torque
  - Not derived: joints/j2.md#effort_limit: needs motors/j2.md#holding_torque, gearboxes/j2.md#max_permissible_torque
  - Not derived: joints/j3.md#effort_limit: needs motors/j3.md#holding_torque, gearboxes/j3.md#max_permissible_torque
  - Not derived: joints/j4.md#effort_limit: needs motors/j4.md#holding_torque, gearboxes/j4.md#max_permissible_torque
  - Not derived: joints/j5.md#effort_limit: needs motors/j5.md#holding_torque, gearboxes/j5.md#max_permissible_torque
  - Not derived: joints/j6.md#effort_limit: needs motors/j6.md#holding_torque, gearboxes/j6.md#max_permissible_torque
  - Not derived: grippers/gripper.md#jaw_force: needs grippers/gripper.md#jaw_stroke, #servo_open_angle and motors/gripper-servo.md#stall_torque
  - Not derived: grippers/gripper.md#jaw_speed: needs grippers/gripper.md#jaw_stroke, #servo_open_angle and motors/gripper-servo.md#seconds_per_60deg

- Ingested `/documents/petg.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 0 new quantities, no pages changed.

- Ingested `/documents/aluminum-6061.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 0 new quantities, no pages changed.

- Ingested `/documents/servo-ds3225.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 0 new quantities, no pages changed.

- Ingested `/documents/motor-j6-ocr.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 0 new quantities, no pages changed.

- Ingested `/documents/motor-j6.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 0 new quantities, no pages changed.

- Ingested `/documents/motor-j5.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 0 new quantities, no pages changed.

- Ingested `/documents/motor-j4.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 0 new quantities, no pages changed.

- Ingested `/documents/motor-j3.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 0 new quantities, no pages changed.

- Ingested `/documents/motor-j2.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 0 new quantities, no pages changed.

- Ingested `/documents/motor-j1.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 0 new quantities, no pages changed.

- Ingested `/documents/gripper-driver-values.csv` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 0 new quantities, no pages changed.

- Ingested `/documents/ar4-manual.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 0 new quantities, no pages changed.

- Ingested `/documents/ar4-dh.xlsm` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 4 new quantities on joints/j6.md.

- Ingested `/documents/ar4-manual.pdf` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 3 new quantities on grippers/gripper.md, links/base.md.

- Ingested `/documents/ar4-motors.xlsx` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 8 new quantities on gearboxes/j1.md, gearboxes/j2.md, gearboxes/j3.md, gearboxes/j4.md, gearboxes/j5.md, gearboxes/j6.md.

- Ingested `/documents/ar4-dh.xlsm` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 16 new quantities on joints/j1.md, joints/j2.md, joints/j3.md, joints/j4.md, joints/j5.md, joints/j6.md.

## 2026-11-28

- Ingested `/documents/ar4-motors.xlsx` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 0 new quantities, no pages changed.

- Ingested `/documents/ar4-motors.xlsx` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 0 new quantities, no pages changed.

- Ingested `/documents/ar4-dh.xlsm` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 0 new quantities, no pages changed.

## 2026-11-27

- Ingested `/documents/driver-values.csv` with twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free): 6 new quantities on joints/j1.md, joints/j2.md, joints/j3.md, joints/j4.md, joints/j5.md, joints/j6.md.
