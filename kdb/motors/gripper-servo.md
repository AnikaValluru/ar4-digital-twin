---
type: Motor
title: Gripper servo
quantities:
  seconds_per_60deg:
    value: 0.16
    unit: s
    source: servo-ds3225-p2-t
  stall_torque:
    value: 24.5
    unit: kg cm
    source: servo-ds3225-p2-t-3
sources:
- id: servo-ds3225-p2-t
  resource: /documents/servo-ds3225.pdf
  page: 2
  table: 1
  row: 8
  column: 4
  value: 0.16 sec/60°
  bbox:
  - 340.99
  - 639.7
  - 397.21
  - 649.84
  table_title: Electrical Specification
  row_label: Operating speed (at no load)
- id: servo-ds3225-p2-t-3
  resource: /documents/servo-ds3225.pdf
  page: 2
  table: 1
  row: 9
  column: 4
  value: 24.5 kg-cm
  bbox:
  - 344.59
  - 622.3
  - 393.68
  - 632.26
  table_title: Electrical Specification
  row_label: Stall torque (at locked)
generated:
  by: twinagent ingest (nvidia/nemotron-3-ultra-550b-a55b:free)
  at: '2026-11-29T04:00:19+00:00'
---

# Gripper servo

- seconds_per_60deg: 0.16 s[^servo-ds3225-p2-t]
- stall_torque: 24.5 kg cm[^servo-ds3225-p2-t-3]

[^servo-ds3225-p2-t]: /documents/servo-ds3225.pdf, page 2, Electrical Specification: Operating speed (at no load)
[^servo-ds3225-p2-t-3]: /documents/servo-ds3225.pdf, page 2, Electrical Specification: Stall torque (at locked)
