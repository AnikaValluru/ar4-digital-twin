---
type: Evaluation
title: 'Evaluation practice-30000: pick then place, seed 30000'
generated:
  by: rl/judge.py
  at: '2026-12-02T02:33:17Z'
seed: 30000
episodes: 512
success_rate: 0.90625
pick_success: 0.984375
failures:
  'pick: cube beyond 1 m': 0.001953
  'pick: timed out': 0.013672
  'place: timed out': 0.078125
judged_by: rl/judge.py
weights:
- /content/drive/MyDrive/ar4-runs/skills/pick.pt
- /content/drive/MyDrive/ar4-runs/skills/place.pt
trace:
- ../../evaluations/practice-30000-trace.npz
- ../../evaluations/practice-30000-episodes.csv
executor_disagreements: 0
explanation: 'The arm put the cube in the box with the gripper empty in 464 of 512
  episodes (90.6%) drawn from seed 30000. Pick held the cube in 504 episodes (98.4%);
  the most common failure was place: timed out (40 episodes). The judge decided every
  episode from the logged state; its verdict and the executor''s claim differ in 0
  episodes.'
---

# Evaluation practice-30000: pick then place, seed 30000
