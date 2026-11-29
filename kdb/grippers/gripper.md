---
type: Gripper
title: Gripper
material: /materials/petg.md
material_source: ar4-manual-p283
quantities:
  jaw_stroke:
    value: 14.0
    unit: mm
    source: gripper-driver-values-c2
  servo_open_angle:
    value: 35.0
    unit: deg
    source: gripper-driver-values-c3
  jaw_force:
    value: 52.41723889652746
    unit: N
    formula: (/motors/gripper-servo.md#stall_torque * 0.0980665) / (2 * ((/grippers/gripper.md#jaw_stroke * 0.001) / (/grippers/gripper.md#servo_open_angle * 0.017453292519943295)))
  jaw_speed:
    value: 0.15
    unit: m/s
    formula: 1.0471975511965976 / /motors/gripper-servo.md#seconds_per_60deg * ((/grippers/gripper.md#jaw_stroke * 0.001) / (/grippers/gripper.md#servo_open_angle * 0.017453292519943295))
sources:
- id: ar4-manual-p283
  resource: /documents/ar4-manual.pdf
  page: 283
  quote: (3D print – PETG 50% infill)
  bbox:
  - 31.2
  - 122.35
  - 178.57
  - 135.72
- id: gripper-driver-values-c2
  resource: /documents/gripper-driver-values.csv
  cell: C2
  value: '14'
- id: gripper-driver-values-c3
  resource: /documents/gripper-driver-values.csv
  cell: C3
  value: '35'
generated:
  by: twinagent derive
  at: '2026-11-29T04:00:36+00:00'
---

# Gripper

- material: [Petg](/materials/petg.md)[^ar4-manual-p283]
- jaw_stroke: 14.0 mm[^gripper-driver-values-c2]
- servo_open_angle: 35.0 deg[^gripper-driver-values-c3]
- jaw_force: 52.41723889652746 N, computed as `(/motors/gripper-servo.md#stall_torque * 0.0980665) / (2 * ((/grippers/gripper.md#jaw_stroke * 0.001) / (/grippers/gripper.md#servo_open_angle * 0.017453292519943295)))`
- jaw_speed: 0.15 m/s, computed as `1.0471975511965976 / /motors/gripper-servo.md#seconds_per_60deg * ((/grippers/gripper.md#jaw_stroke * 0.001) / (/grippers/gripper.md#servo_open_angle * 0.017453292519943295))`

[^ar4-manual-p283]: /documents/ar4-manual.pdf, page 283
[^gripper-driver-values-c2]: /documents/gripper-driver-values.csv, cell C2
[^gripper-driver-values-c3]: /documents/gripper-driver-values.csv, cell C3
