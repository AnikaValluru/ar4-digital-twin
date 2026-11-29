"""The task in PDDL, and its plan: a breadth-first search over the domain's ground actions.

    python -m rl.plan        # prints the plan, which is pick then place

The plan is always pick, then place; it is still found from rl/domain.pddl and rl/problem.pddl, because the
predicates there are what each skill's reset, success test and precondition in the executor stand for.
"""

from __future__ import annotations

import itertools
from collections import deque
from pathlib import Path

from pddl import parse_domain, parse_problem

HERE = Path(__file__).resolve().parent


def _atoms(formula, binding) -> list[tuple[bool, tuple]]:
    """A conjunction of (possibly negated) predicates as (positive, (name, *objects)) pairs."""
    parts = getattr(formula, "operands", None) or [formula]
    out = []
    for p in parts:
        positive = type(p).__name__ != "Not"
        atom = p if positive else p.argument
        out.append((positive, (atom.name, *[binding.get(t.name, t.name) for t in atom.terms])))
    return out


def plan(domain=HERE / "domain.pddl", problem=HERE / "problem.pddl") -> list[tuple]:
    d, p = parse_domain(domain), parse_problem(problem)
    objects = {o.name: set(o.type_tags) for o in p.objects}
    start = frozenset((a.name, *[t.name for t in a.terms]) for a in p.init)
    goal = _atoms(p.goal, {})
    ground = []
    for action in d.actions:
        params = list(action.parameters)
        choices = [[o for o, tags in objects.items() if set(v.type_tags) <= tags] for v in params]
        for combo in itertools.product(*choices):
            binding = {v.name: o for v, o in zip(params, combo)}
            ground.append(((action.name, *combo), _atoms(action.precondition, binding), _atoms(action.effect, binding)))
    seen, queue = {start}, deque([(start, [])])
    while queue:
        state, steps = queue.popleft()
        if all((atom in state) == pos for pos, atom in goal):
            return steps
        for name, pre, eff in ground:
            if all((atom in state) == pos for pos, atom in pre):
                nxt = frozenset({a for a in state if (False, a) not in eff} | {a for pos, a in eff if pos})
                if nxt not in seen:
                    seen.add(nxt)
                    queue.append((nxt, steps + [name]))
    raise ValueError("the goal cannot be reached")


if __name__ == "__main__":
    for step in plan():
        print(" ".join(step))
