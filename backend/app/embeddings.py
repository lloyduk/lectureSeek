"""Turn text into vectors. Chunks and queries must use the same model to be comparable.

Changing the model means indexing every lecture again (and maybe changing the vector size
in schema.sql).
"""

from functools import lru_cache

from fastembed import TextEmbedding

MODEL = "BAAI/bge-small-en-v1.5"
MODEL_DIR = "/models/bge-small"  # baked into the image, see Dockerfile
THREADS = 4

# This model expects an instruction before a search query, and nothing before the passages
# being searched. fastembed does not add it for us.
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


@lru_cache(maxsize=1)
def _model() -> TextEmbedding:
    return TextEmbedding(MODEL, specific_model_path=MODEL_DIR, threads=THREADS)


def embed_chunks(texts: list[str]) -> list[str]:
    return [_to_pgvector(vector) for vector in _model().embed(texts, batch_size=16)]


def embed_query(query: str) -> str:
    return _to_pgvector(next(iter(_model().embed([QUERY_PREFIX + query]))))


def _to_pgvector(vector) -> str:
    return "[" + ",".join(map(str, vector.tolist())) + "]"
