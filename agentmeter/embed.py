"""Text embeddings for errors and diffs.

Default: a dependency-free hashed character n-gram embedding (fast, offline,
good at "same error, slightly different wording"). If `fastembed` is
installed and AGENTMETER_EMBED=fastembed, we use BAAI/bge-small-en-v1.5
(384 dims, CPU) as the build plan describes.
"""
import math
import os
import re
import zlib

DIMS = 512


class HashEmbedder:
    name = "hash-ngram-512"

    def embed(self, text: str) -> list[float]:
        text = re.sub(r"\s+", " ", text.lower()).strip()
        vec = [0.0] * DIMS
        if not text:
            return vec
        feats = [text[i:i + n] for n in (3, 4, 5) for i in range(max(1, len(text) - n + 1))]
        feats += ["w:" + w for w in re.findall(r"[a-z_][a-z0-9_]+", text)]
        for f in feats:
            h = zlib.crc32(f.encode())
            vec[h % DIMS] += 1.0 if (h >> 16) & 1 else -1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]


class FastEmbedder:
    name = "bge-small-en-v1.5"

    def __init__(self):
        from fastembed import TextEmbedding
        self.model = TextEmbedding("BAAI/bge-small-en-v1.5")

    def embed(self, text: str) -> list[float]:
        return [float(x) for x in next(iter(self.model.embed([text or " "])))]


_embedder = None


def get_embedder():
    global _embedder
    if _embedder is None:
        if os.environ.get("AGENTMETER_EMBED") == "fastembed":
            _embedder = FastEmbedder()
        else:
            _embedder = HashEmbedder()
    return _embedder


def cosine(a, b) -> float:
    if not a or not b:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0
