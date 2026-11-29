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
  base_length:
    value: 60.0
    unit: mm
    source: gripper-step-measurements-c2
  base_width:
    value: 37.8
    unit: mm
    source: gripper-step-measurements-c3
  base_height:
    value: 26.4
    unit: mm
    source: gripper-step-measurements-c4
  base_volume:
    value: 19.961
    unit: cm^3
    source: gripper-step-measurements-c5
  carriage_length:
    value: 72.0
    unit: mm
    source: gripper-step-measurements-c6
  carriage_width:
    value: 43.55
    unit: mm
    source: gripper-step-measurements-c7
  carriage_height:
    value: 20.35
    unit: mm
    source: gripper-step-measurements-c8
  carriage_volume:
    value: 23.629
    unit: cm^3
    source: gripper-step-measurements-c9
  jaw_length:
    value: 34.3
    unit: mm
    source: gripper-step-measurements-c10
  jaw_width:
    value: 31.35
    unit: mm
    source: gripper-step-measurements-c11
  jaw_thickness:
    value: 30.86
    unit: mm
    source: gripper-step-measurements-c12
  jaw_volume:
    value: 6.547
    unit: cm^3
    source: gripper-step-measurements-c13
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
- id: gripper-step-measurements-c2
  resource: /documents/gripper-step-measurements.csv
  cell: C2
  value: '60.00'
- id: gripper-step-measurements-c3
  resource: /documents/gripper-step-measurements.csv
  cell: C3
  value: '37.80'
- id: gripper-step-measurements-c4
  resource: /documents/gripper-step-measurements.csv
  cell: C4
  value: '26.40'
- id: gripper-step-measurements-c5
  resource: /documents/gripper-step-measurements.csv
  cell: C5
  value: '19.961'
- id: gripper-step-measurements-c6
  resource: /documents/gripper-step-measurements.csv
  cell: C6
  value: '72.00'
- id: gripper-step-measurements-c7
  resource: /documents/gripper-step-measurements.csv
  cell: C7
  value: '43.55'
- id: gripper-step-measurements-c8
  resource: /documents/gripper-step-measurements.csv
  cell: C8
  value: '20.35'
- id: gripper-step-measurements-c9
  resource: /documents/gripper-step-measurements.csv
  cell: C9
  value: '23.629'
- id: gripper-step-measurements-c10
  resource: /documents/gripper-step-measurements.csv
  cell: C10
  value: '34.30'
- id: gripper-step-measurements-c11
  resource: /documents/gripper-step-measurements.csv
  cell: C11
  value: '31.35'
- id: gripper-step-measurements-c12
  resource: /documents/gripper-step-measurements.csv
  cell: C12
  value: '30.86'
- id: gripper-step-measurements-c13
  resource: /documents/gripper-step-measurements.csv
  cell: C13
  value: '6.547'
generated:
  by: twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free)
  at: '2026-11-29T19:10:11+00:00'
---

# Gripper

- material: [Petg](/materials/petg.md)[^ar4-manual-p283]
- jaw_stroke: 14.0 mm[^gripper-driver-values-c2]
- servo_open_angle: 35.0 deg[^gripper-driver-values-c3]
- jaw_force: 52.41723889652746 N, computed as `(/motors/gripper-servo.md#stall_torque * 0.0980665) / (2 * ((/grippers/gripper.md#jaw_stroke * 0.001) / (/grippers/gripper.md#servo_open_angle * 0.017453292519943295)))`
- jaw_speed: 0.15 m/s, computed as `1.0471975511965976 / /motors/gripper-servo.md#seconds_per_60deg * ((/grippers/gripper.md#jaw_stroke * 0.001) / (/grippers/gripper.md#servo_open_angle * 0.017453292519943295))`
- base_length: 60.0 mm[^gripper-step-measurements-c2]
- base_width: 37.8 mm[^gripper-step-measurements-c3]
- base_height: 26.4 mm[^gripper-step-measurements-c4]
- base_volume: 19.961 cm^3[^gripper-step-measurements-c5]
- carriage_length: 72.0 mm[^gripper-step-measurements-c6]
- carriage_width: 43.55 mm[^gripper-step-measurements-c7]
- carriage_height: 20.35 mm[^gripper-step-measurements-c8]
- carriage_volume: 23.629 cm^3[^gripper-step-measurements-c9]
- jaw_length: 34.3 mm[^gripper-step-measurements-c10]
- jaw_width: 31.35 mm[^gripper-step-measurements-c11]
- jaw_thickness: 30.86 mm[^gripper-step-measurements-c12]
- jaw_volume: 6.547 cm^3[^gripper-step-measurements-c13]

[^ar4-manual-p283]: /documents/ar4-manual.pdf, page 283
[^gripper-driver-values-c2]: /documents/gripper-driver-values.csv, cell C2
[^gripper-driver-values-c3]: /documents/gripper-driver-values.csv, cell C3
[^gripper-step-measurements-c2]: /documents/gripper-step-measurements.csv, cell C2
[^gripper-step-measurements-c3]: /documents/gripper-step-measurements.csv, cell C3
[^gripper-step-measurements-c4]: /documents/gripper-step-measurements.csv, cell C4
[^gripper-step-measurements-c5]: /documents/gripper-step-measurements.csv, cell C5
[^gripper-step-measurements-c6]: /documents/gripper-step-measurements.csv, cell C6
[^gripper-step-measurements-c7]: /documents/gripper-step-measurements.csv, cell C7
[^gripper-step-measurements-c8]: /documents/gripper-step-measurements.csv, cell C8
[^gripper-step-measurements-c9]: /documents/gripper-step-measurements.csv, cell C9
[^gripper-step-measurements-c10]: /documents/gripper-step-measurements.csv, cell C10
[^gripper-step-measurements-c11]: /documents/gripper-step-measurements.csv, cell C11
[^gripper-step-measurements-c12]: /documents/gripper-step-measurements.csv, cell C12
[^gripper-step-measurements-c13]: /documents/gripper-step-measurements.csv, cell C13
