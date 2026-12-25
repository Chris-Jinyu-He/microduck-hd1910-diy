"""A small spatial-moment video JEPA. No input labels, velocities, or collision code."""
from copy import deepcopy
import torch
from torch import nn
from torch.nn import functional as F


class SpatialEncoder(nn.Module):
    """Eight learned attention maps x eight fixed spatial basis functions.

    Moment pooling preserves location in a single-object world. Blank frames map
    to zero. The intensity prior is specific to a bright object on a dark field.
    """
    def __init__(self):
        super().__init__()
        self.local = nn.Sequential(nn.Conv2d(1, 8, 3, padding=1), nn.SiLU(),
                                   nn.Conv2d(8, 8, 1))
        r = (torch.arange(32) + .5)/16 - 1
        y, x = torch.meshgrid(r, r, indexing="ij")
        basis = torch.stack([x, y, x*y, x*x, y*y, x**3, y**3, torch.ones_like(x)], -1)
        self.register_buffer("basis", basis.reshape(-1, 8))

    def pooled(self, image32):
        contrast = F.relu(image32 - .18)
        weights = (contrast * torch.sigmoid(self.local(image32))).flatten(2)
        weights = weights / (weights.sum(-1, keepdim=True) + 1e-4)
        return (weights @ self.basis).flatten(1)

    def forward(self, images):
        return self.pooled(F.avg_pool2d(images, 2))


class TinyJEPA(nn.Module):
    def __init__(self):
        super().__init__()
        self.encoder = SpatialEncoder()
        self.predictor = nn.Sequential(nn.Linear(192, 192), nn.SiLU(), nn.Linear(192, 192),
                                       nn.SiLU(), nn.Linear(192, 128), nn.SiLU(), nn.Linear(128, 64))
        self.readout = nn.Linear(64, 2, bias=True).requires_grad_(False)

    def predict(self, z):
        a,b,c = z.reshape(-1, 3, 64).unbind(dim=1)
        return c + self.predictor(torch.cat([c, (c-b)*2, (b-a)*2], dim=1))

    def forward(self, frames):
        z = self.encoder(frames.reshape(-1,1,64,64))
        return self.readout(self.predict(z)).clamp(0,64)

    def teacher(self):
        return deepcopy(self.encoder).eval().requires_grad_(False)


def objective(model, teacher, batch):
    # batch contains three past frames and one future frame, pre-pooled to 32x32.
    z = model.encoder.pooled(batch[:, :3].reshape(-1,1,32,32))
    pred = model.predict(z)
    with torch.no_grad():
        goal = teacher.pooled(batch[:, 3:4])
    spread = torch.sqrt(z.var(dim=0, unbiased=False) + 1.e-4)
    var_penalty = F.relu(.25 - spread).mean()
    return (pred-goal).square().mean() + .02 * var_penalty


@torch.no_grad()
def update_ema(teacher, student, rate=.99):
    for t,s in zip(teacher.parameters(),student.parameters()):
        t.mul_(rate).add_(s,alpha=1-rate)
