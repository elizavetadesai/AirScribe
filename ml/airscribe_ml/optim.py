"""Explicit, reproducible learning rates for pretrained CNN fine-tuning."""
import torch


def make_optimizer(model,cnn_lr_scale=1.0):
    if not 0 < cnn_lr_scale <= 1:raise ValueError('CNN learning-rate scale must be in (0,1]')
    if cnn_lr_scale == 1:
        return torch.optim.AdamW(model.parameters(),lr=1e-3,weight_decay=1e-4)
    if model.mode != 'spatial':raise ValueError('Differential rates require spatial mode')
    return torch.optim.AdamW([{'params':model.cnn.parameters(),'lr':1e-3*cnn_lr_scale},
                             {'params':model.head.parameters(),'lr':1e-3}],weight_decay=1e-4)
