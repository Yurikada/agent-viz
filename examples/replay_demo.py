"""build_replay のデモ: 焼きなまし風の点配置が徐々に改善するSVGフレーム列。"""

import math
import random
from pathlib import Path

from agentviz import build_replay

N, TURNS = 40, 60


def main():
    rng = random.Random(7)
    pts = [[rng.uniform(20, 380), rng.uniform(20, 380)] for _ in range(N)]
    goal = [
        [200 + 150 * math.cos(2 * math.pi * i / N), 200 + 150 * math.sin(2 * math.pi * i / N)]
        for i in range(N)
    ]
    frames, infos, events = [], [], [(0, "初期配置")]
    for t in range(TURNS):
        a = t / (TURNS - 1)
        cur = [
            [p[0] * (1 - a) + g[0] * a + rng.gauss(0, 8 * (1 - a)),
             p[1] * (1 - a) + g[1] * a + rng.gauss(0, 8 * (1 - a))]
            for p, g in zip(pts, goal)
        ]
        energy = sum(
            math.dist(c, g) for c, g in zip(cur, goal)
        )
        circles = "".join(
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5" fill="#137dae" opacity="0.8"/>'
            for x, y in cur
        )
        frames.append(
            f'<svg viewBox="0 0 400 400" width="400" height="400">'
            f'<rect width="400" height="400" fill="none" stroke="#888"/>{circles}</svg>'
        )
        infos.append(f"turn {t}  energy={energy:,.0f}")
        if t == TURNS // 2:
            events.append((t, "温度半減点"))
    events.append((TURNS - 1, "最終状態"))

    out = Path(__file__).resolve().parents[1] / "demo" / "out" / "replay_demo.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    build_replay(frames, out, title="replay demo (annealing)", infos=infos,
                 events=events, interval_ms=80)
    print(f"replay -> {out}")


if __name__ == "__main__":
    main()
