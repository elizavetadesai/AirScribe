"""AirScribeNet: two-branch CNN + BiGRU classifier.

    image (1x64x64) --CNN--> 128-d  \
                                      concat -> MLP -> 11 class logits
    sequence (64x6) --BiGRU--> 128-d /

mode="cnn" or "gru" uses one branch with its own linear head (for the
ablation), mode="fusion" uses both. The CNN is the computer-vision part: it
reads the drawing as a picture. The GRU reads how the fingertip moved over time.

mode="spatial" retains a 4x4 CNN feature grid instead of globally pooling to
1x1, preserving relative stroke placement. "spatial_fusion" combines that
branch with the GRU. Both retain the original input and class contracts.
"spatial_ensemble" averages probabilities from separately trained spatial and
spatial_fusion models with fixed equal weights.
"geometry" uses ordered x/y, directions and turning in a temporal CNN, ignoring
timing. "geometry_ensemble" equally averages spatial and geometry probabilities.
"""
from __future__ import annotations

import torch
import torch.nn as nn
import torch.nn.functional as F

from .classes import NUM_CLASSES
from .preprocess import IMG_SIZE, N_FEATURES, N_POINTS

EMB = 128


def _block(cin: int, cout: int) -> nn.Sequential:
    return nn.Sequential(
        nn.Conv2d(cin, cout, 3, padding=1, bias=False), nn.BatchNorm2d(cout), nn.ReLU(inplace=True),
        nn.Conv2d(cout, cout, 3, padding=1, bias=False), nn.BatchNorm2d(cout), nn.ReLU(inplace=True),
        nn.MaxPool2d(2),
    )


class CNNBranch(nn.Module):
    def __init__(self, emb: int = EMB, dropout: float = 0.2, grid: int = 1):
        super().__init__()
        self.features = nn.Sequential(_block(1, 32), _block(32, 64), _block(64, 128))  # 64->8 px
        self.pool = nn.AdaptiveAvgPool2d(grid)
        self.proj = nn.Sequential(nn.Flatten(), nn.Dropout(dropout), nn.Linear(128 * grid * grid, emb), nn.ReLU(inplace=True))

    def forward(self, img: torch.Tensor) -> torch.Tensor:  # (B,1,64,64)
        return self.proj(self.pool(self.features(img)))


class GRUBranch(nn.Module):
    def __init__(self, n_features: int = N_FEATURES, hidden: int = 96, emb: int = EMB, dropout: float = 0.2):
        super().__init__()
        self.inp = nn.Sequential(nn.Linear(n_features, 64), nn.ReLU(inplace=True))
        self.gru = nn.GRU(64, hidden, num_layers=2, batch_first=True, bidirectional=True, dropout=dropout)
        self.proj = nn.Sequential(nn.Dropout(dropout), nn.Linear(4 * hidden, emb), nn.ReLU(inplace=True))

    def forward(self, seq: torch.Tensor) -> torch.Tensor:  # (B,64,6)
        out, h = self.gru(self.inp(seq))           # out (B,T,2H), h (layers*2,B,H)
        last = torch.cat([h[-2], h[-1]], dim=1)    # final forward + backward states
        return self.proj(torch.cat([last, out.mean(1)], dim=1))


class GeometryBranch(nn.Module):
    """Ordered position, direction and turning; ignores unreliable timing."""
    def __init__(self):
        super().__init__()
        layers=[]
        for cin,cout,k,d in [(6,64,7,1),(64,96,5,2),(96,128,3,4)]:
            layers.extend([nn.Conv1d(cin,cout,k,padding=d*(k//2),dilation=d,bias=False),nn.BatchNorm1d(cout),nn.ReLU()])
        self.features=nn.Sequential(*layers)
        self.proj=nn.Sequential(nn.AdaptiveAvgPool1d(8),nn.Flatten(),nn.Dropout(.2),nn.Linear(128*8,128),nn.ReLU())

    def forward(self,seq):
        xy=seq[:,:,:2]
        delta=xy[:,1:]-xy[:,:-1]
        direction=delta/torch.sqrt((delta*delta).sum(-1,keepdim=True).clamp_min(1e-8))
        direction=F.pad(direction,(0,0,1,0))
        prev=F.pad(direction[:,:-1],(0,0,1,0))
        dot=(direction*prev).sum(-1,keepdim=True)
        cross=(prev[:,:,0]*direction[:,:,1]-prev[:,:,1]*direction[:,:,0]).unsqueeze(-1)
        return self.proj(self.features(torch.cat([xy,direction,dot,cross],-1).transpose(1,2)))


class ResidualBlock(nn.Module):
    """Two convolutions with a learned projection only at scale changes."""
    def __init__(self, cin, cout, stride=1):
        super().__init__()
        self.body = nn.Sequential(
            nn.Conv2d(cin, cout, 3, stride=stride, padding=1, bias=False),
            nn.BatchNorm2d(cout), nn.ReLU(inplace=True),
            nn.Conv2d(cout, cout, 3, padding=1, bias=False), nn.BatchNorm2d(cout))
        self.skip = nn.Identity() if cin == cout and stride == 1 else nn.Sequential(
            nn.Conv2d(cin, cout, 1, stride=stride, bias=False), nn.BatchNorm2d(cout))

    def forward(self, x):
        return F.relu(self.body(x) + self.skip(x))


class ResidualSpatialBranch(nn.Module):
    """Small residual image encoder; retain a 4x4 grid for stroke placement."""
    def __init__(self):
        super().__init__()
        self.features = nn.Sequential(
            nn.Conv2d(1, 16, 3, padding=1, bias=False), nn.BatchNorm2d(16), nn.ReLU(),
            ResidualBlock(16, 16, 2), ResidualBlock(16, 16),
            ResidualBlock(16, 32, 2), ResidualBlock(32, 32),
            ResidualBlock(32, 64, 2), ResidualBlock(64, 64))
        self.proj = nn.Sequential(nn.AdaptiveAvgPool2d(4), nn.Flatten(),
            nn.Dropout(.2), nn.Linear(64 * 4 * 4, EMB), nn.ReLU())

    def forward(self, image):
        return self.proj(self.features(image))


class AirScribeNet(nn.Module):
    def __init__(self, mode: str = "fusion", num_classes: int = NUM_CLASSES,
                 modality_dropout: float = 0.15):
        super().__init__()
        if mode=='residual_spatial':
            self.mode=mode; self.cnn=ResidualSpatialBranch(); self.head=nn.Linear(EMB,num_classes)
            return
        if mode=='geometry':
            self.mode=mode;self.geometry=GeometryBranch();self.head=nn.Linear(128,num_classes)
            return
        if mode=='geometry_ensemble':
            self.mode=mode;self.spatial=AirScribeNet('spatial',num_classes);self.geometry=AirScribeNet('geometry',num_classes)
            return
        if mode == "spatial_ensemble":
            self.mode = mode
            self.spatial = AirScribeNet("spatial", num_classes)
            self.spatial_fusion = AirScribeNet("spatial_fusion", num_classes)
            return
        assert mode in ("cnn", "gru", "fusion", "spatial", "spatial_fusion")
        self.mode = mode
        self.modality_dropout = modality_dropout
        self.cnn = CNNBranch(grid=4 if mode.startswith("spatial") else 1) if mode != "gru" else None
        self.gru = GRUBranch() if mode in ("gru", "fusion", "spatial_fusion") else None
        if mode in ("fusion", "spatial_fusion"):
            self.head = nn.Sequential(nn.Linear(2 * EMB, 128), nn.ReLU(inplace=True), nn.Dropout(0.3),
                                      nn.Linear(128, num_classes))
        else:
            self.head = nn.Linear(EMB, num_classes)

    def forward(self, img: torch.Tensor, seq: torch.Tensor) -> torch.Tensor:
        if self.mode=='geometry':return self.head(self.geometry(seq))
        if self.mode=='geometry_ensemble':
            a=F.log_softmax(self.spatial(img,seq),dim=1)
            b=F.log_softmax(self.geometry(img,seq),dim=1)
            return torch.logsumexp(torch.stack([a,b]),dim=0)-0.6931471805599453
        if self.mode == "spatial_ensemble":
            # Equal probability average, encoded as log-probabilities so the
            # existing backend softmax contract remains unchanged.
            a = F.log_softmax(self.spatial(img, seq), dim=1)
            b = F.log_softmax(self.spatial_fusion(img, seq), dim=1)
            return torch.logsumexp(torch.stack([a, b]), dim=0) - 0.6931471805599453
        if self.mode in ("cnn", "spatial", "residual_spatial"):
            return self.head(self.cnn(img))
        if self.mode == "gru":
            return self.head(self.gru(seq))
        a, b = self.cnn(img), self.gru(seq)
        if self.training and self.modality_dropout > 0:
            # randomly hide one branch so the model cannot rely on only one of them
            r = torch.rand(a.shape[0], 1, device=a.device)
            a = a * (r >= self.modality_dropout / 2).float()
            b = b * ((r < self.modality_dropout / 2) | (r >= self.modality_dropout)).float()
        return self.head(torch.cat([a, b], dim=1))

    def load_branches(self, ckpt_paths: list[str]) -> list[str]:
        """Copy pretrained branch weights (cnn.* / gru.*) from checkpoints."""
        loaded = []
        own = self.state_dict()
        for path in ckpt_paths:
            sd = torch.load(path, map_location="cpu", weights_only=False)["model"]
            take = {k: v for k, v in sd.items()
                    if k.split(".")[0] in ("cnn", "gru") and k in own and own[k].shape == v.shape}
            own.update(take)
            loaded += sorted({k.split(".")[0] for k in take})
        self.load_state_dict(own)
        return loaded


def count_params(model: nn.Module) -> int:
    return sum(p.numel() for p in model.parameters())


def augment_images(img: torch.Tensor, max_rot_deg: float = 8, scale=(0.9, 1.1), shift: float = 0.06):
    """Small random affine warp on a batch of images (on GPU if available)."""
    b = img.shape[0]
    ang = (torch.rand(b, device=img.device) * 2 - 1) * max_rot_deg * 3.14159 / 180
    sc = torch.empty(b, device=img.device).uniform_(*scale)
    tx, ty = [(torch.rand(b, device=img.device) * 2 - 1) * shift for _ in range(2)]
    cos, sin = torch.cos(ang) / sc, torch.sin(ang) / sc
    theta = torch.stack([torch.stack([cos, -sin, tx], 1), torch.stack([sin, cos, ty], 1)], 1)
    grid = F.affine_grid(theta, img.shape, align_corners=False)
    return F.grid_sample(img, grid, align_corners=False, padding_mode="zeros")


INPUT_SHAPES = {"image": (1, 1, IMG_SIZE, IMG_SIZE), "sequence": (1, N_POINTS, N_FEATURES)}
