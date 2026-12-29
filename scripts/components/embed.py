"""Local-only BGE-small-zh worker. One UTF-8 JSON request and response per batch."""

import json
import sys
from pathlib import Path

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer


def score(folder, resume, jobs):
    tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=512)
    tokenizer.no_padding()
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(
        str(folder / "model_int8.onnx"), options, providers=["CPUExecutionProvider"]
    )
    names = {i.name for i in session.get_inputs()}

    def encode(texts):
        # Group similar lengths to keep padding and memory bounded on CPU.
        tokens = [tokenizer.encode(text[:6000]).ids for text in texts]
        order = sorted(range(len(tokens)), key=lambda i: len(tokens[i]))
        result = [None] * len(tokens)
        for start in range(0, len(order), 12):
            batch = order[start : start + 12]
            width = len(tokens[batch[-1]])
            ids = np.zeros((len(batch), width), dtype=np.int64)
            mask = np.zeros_like(ids)
            for j, k in enumerate(batch):
                ids[j, : len(tokens[k])] = tokens[k]
                mask[j, : len(tokens[k])] = 1
            inputs = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in names:
                inputs["token_type_ids"] = np.zeros_like(ids)
            hidden = session.run(["last_hidden_state"], inputs)[0]
            cls = hidden[:, 0, :]
            unit = cls / np.maximum(np.linalg.norm(cls, axis=1, keepdims=True), 1e-12)
            for j, k in enumerate(batch):
                result[k] = unit[j].copy()
        return np.stack(result)

    query = encode([resume])[0]
    unique = list(dict.fromkeys(jobs))
    values = {}
    for start in range(0, len(unique), 96):
        texts = unique[start : start + 96]
        scores = np.clip(encode(texts) @ query, 0.0, 1.0)
        values.update(zip(texts, scores.tolist()))
    return [values[text] for text in jobs]


if __name__ == "__main__":
    root = (
        Path(sys.executable if getattr(sys, "frozen", False) else __file__)
        .resolve()
        .parent
    )
    data = json.load(sys.stdin.buffer)
    result = score(root, data["resume"], data["jobs"])
    sys.stdout.buffer.write(json.dumps(result, allow_nan=False).encode("ascii"))
