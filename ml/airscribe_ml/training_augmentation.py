"""Training-only bounded raster distortions for single-image recognizers.

Inspired by handwriting augmentation, not a patient movement simulator.
Never use with a sequence branch: image/sequence geometry would disagree.
"""
import torch
from torch.nn import functional as F

STROKE_CONFIG = dict(rotation_deg=6., scale=[.95, 1.05], shift_normalized=.025,
                     elastic_max_pixels=1.5, field_grid=5, keep_original_probability=.2,
                     ink_mass_ratio=[.85, 1.15])


def augment_training_images(image, profile="none"):
    if profile == "none":
        return image
    if profile != "stroke":
        raise ValueError(f"Unsupported augmentation: {profile}")
    batch, _, height, width = image.shape
    angle = (torch.rand(batch, device=image.device) * 2 - 1) * (6 * torch.pi / 180)
    scale = torch.empty(batch, device=image.device).uniform_(.95, 1.05)
    shift = (torch.rand(batch, 2, device=image.device) * 2 - 1) * .025
    cosine, sine = angle.cos()/scale, angle.sin()/scale
    theta = torch.stack([torch.stack([cosine, -sine, shift[:, 0]], 1),
                         torch.stack([sine, cosine, shift[:, 1]], 1)], 1)
    grid = F.affine_grid(theta, image.shape, align_corners=False)
    coarse = torch.rand(batch, 2, 5, 5, device=image.device) * 2 - 1
    field = F.interpolate(coarse, (height, width), mode="bicubic", align_corners=False).clamp(-1, 1)
    amplitude = torch.rand(batch, 1, 1, 1, device=image.device) * 1.5
    pixel_scale = image.new_tensor([2/width, 2/height]).view(1, 2, 1, 1)
    grid = grid + (field * amplitude * pixel_scale).permute(0, 2, 3, 1)
    warped = F.grid_sample(image, grid, align_corners=False, padding_mode="zeros")
    ratio = warped.sum((1, 2, 3)) / image.sum((1, 2, 3)).clamp_min(1e-6)
    accept = (ratio >= .85) & (ratio <= 1.15) & (torch.rand(batch, device=image.device) >= .2)
    return torch.where(accept[:, None, None, None], warped, image)
