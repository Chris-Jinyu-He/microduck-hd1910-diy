"""Seeded toy world. Coordinates refer to pixel centres in a 64x64 square."""
import numpy as np

SIDE, RADIUS, STEP, HORIZON = 64, 3, .2, 2
GRID = np.arange(SIDE, dtype=np.float32) + .5
SPLITS = dict(train=13890, val=23590, test=43210, probe=77220)


def reflect(q):
    """Analytic simulator only. There is no reflection rule inside the neural network."""
    span = SIDE - 2 * RADIUS
    return RADIUS + span - np.abs((q - RADIUS) % (2*span) - span)


def trajectories(rng, n, steps=16):
    p0 = rng.uniform(RADIUS, SIDE - RADIUS, (n, 1, 2))
    direction = rng.uniform(-np.pi, np.pi, (n, 1))
    speed = rng.uniform(3, 10, (n, 1, 1))
    v = np.stack([np.cos(direction), np.sin(direction)], -1) * speed
    return reflect(p0 + v * np.arange(steps)[None, :, None]).astype("f")


def render(xy, visible, rng=None):
    """Draw antialiased discs. No condition labels, velocities or times in the pixels."""
    dx = GRID - xy[..., 0, None]
    dy = GRID - xy[..., 1, None]
    r2 = dy[..., :, None] ** 2 + dx[..., None, :] ** 2
    ink = np.clip((RADIUS ** 2 + RADIUS - r2) / (2 * RADIUS), 0, 1)
    level, bg = 1., 0.
    if rng is not None:
        shape = xy.shape[:-1] + (1, 1)
        level = rng.uniform(.68, 1, shape).astype("f")
        bg = rng.uniform(.01, .12, shape).astype("f")
    result = bg + ink * (level - bg) * visible[..., None, None]
    if rng is not None:
        result += rng.standard_normal(result.shape, dtype=np.float32) * .012
    return np.clip(result, 0, 1).astype("f", copy=False)


def windows(split, n, per_sequence=1):
    """Draw distinct 5-frame windows. Each test trajectory contributes only one sample."""
    rng = np.random.default_rng(SPLITS[split])
    xy = trajectories(rng, n)
    # Frame indices [0, 1, 2] are visible to the predictor, 4 is the future target.
    starts = np.argsort(rng.random((n, 12)), axis=1)[:, :per_sequence]
    idx = (starts[..., None] + np.arange(5)).reshape(-1, 5)
    clips = xy[np.arange(n).repeat(per_sequence)[:, None], idx]
    visible = np.ones((len(clips), 3), bool)
    hidden = np.flatnonzero(rng.random(len(clips)) < .25)
    visible[hidden, rng.integers(0, 3, len(hidden))] = False
    return clips, visible


def observation(clips, visible, rng=None):
    return render(clips[:, :3], visible, rng)


def baselines(past, visible):
    """Both oracle baselines have exact coordinates of visible frames, never future ones."""
    i = np.arange(len(past))
    t = np.argsort(np.where(visible, np.arange(3), -1), axis=1)
    a, b = t[:, -2], t[:, -1]
    last = past[i, b]
    speed = (last - past[i, a]) / (b-a)[:, None]
    # Stop at the field boundary. No knowledge of the reflection law.
    linear = np.clip(last + speed*(4-b)[:, None], RADIUS, SIDE-RADIUS)
    return last, linear


def categories(clips, visible):
    # A velocity change after the last observed instant, including a collision
    # in the most recent observation interval when it alters the next step.
    vel = np.diff(clips, axis=1)
    bounce = np.max(np.abs(vel[:, 2:] - vel[:, 1:2]), axis=(1, 2)) > .001
    seen = visible.all(axis=1)
    return {"all": np.ones(len(clips), bool), "straight": seen & ~bounce,
            "bounce": seen & bounce, "occluded": ~seen}


def demonstration(mode, seed, steps=52):
    rng = np.random.default_rng(seed)
    if mode == "straight":
        # A long constant-velocity diagonal segment with mirrored turns at the edges.
        vel = np.array([3.4, 0.0]) * rng.choice([-1, 1])
    else:
        angle = rng.uniform(.38, 1.19)
        vel = rng.uniform(6.7, 9.8) * np.array([np.cos(angle), np.sin(angle)]) * rng.choice([-1,1],2)
    seq = reflect(rng.uniform(8, 56, 2) + np.arange(steps)[:, None] * vel).astype("f")
    vis = np.ones(steps, bool)
    if mode == "occluded":
        vis[5::6] = False
    return seq, vis
