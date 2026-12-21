import os

import torch
from transformers import HubertModel

HUBERT_DIR = os.environ.get("RVC_HUBERT_DIR", "")


class _Hubert(torch.nn.Module):
    def __init__(self, path: str):
        super().__init__()
        self.model = HubertModel.from_pretrained(path)
        self.final_proj = torch.nn.Linear(768, 256)   # v1 models only; v2 (the voices used here) take layer 12 as is

    def extract_features(self, source, padding_mask=None, output_layer=12):
        out = self.model(source, output_hidden_states=True)
        return (out.hidden_states[output_layer],)


def load_model_ensemble_and_task(paths, suffix=""):
    return [_Hubert(HUBERT_DIR)], None, None
