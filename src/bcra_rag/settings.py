from pathlib import Path
from urllib.parse import urlparse

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Two models, and three different size caps.

    EMBEDDING_* turns each stored passage into numbers so search can compare
    meaning. LLM_* is the chat model that writes the answer. They are not
    interchangeable. data/ holds the downloaded PDFs, the extracted text, and
    the Chroma index. Switching the embedding model means deleting data/index
    and ingesting again.

    embedding_max_chars limits a passage when it is stored.
    max_context_chars limits how much retrieved text survives into the prompt.
    context_chunk_chars clips each passage inside that prompt and inside a
    named-document load.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Paths
    data_dir: Path = Path("data")
    evals_dir: Path = Path("evals")

    # Vectors for the index, a different model from the chat model.
    # auto without a key is the deterministic function.
    embedding_api_key: str = ""
    embedding_base_url: str = "https://api.openai.com/v1"
    embedding_model: str = "text-embedding-3-small"
    embedding_backend: str = "auto"
    embedding_batch_size: int = Field(default=8, ge=1, le=256)
    embedding_timeout_s: float = Field(default=120.0, ge=1.0)
    embedding_max_chars: int = Field(default=2048, ge=256)

    # Chat LLM
    llm_api_key: str = ""
    llm_base_url: str = "https://api.x.ai/v1"
    llm_model: str = "grok-4-1-fast"
    llm_timeout_s: float = Field(default=60.0, ge=1.0)
    llm_enable_thinking: bool = True
    llm_temperature: float = Field(default=0.1, ge=0.0, le=2.0)
    llm_max_tokens: int = Field(default=1500, ge=64)
    max_message_chars: int = Field(default=4000, ge=1)
    max_context_chars: int = Field(default=12000, ge=256)  # retrieve budget rail
    context_chunk_chars: int = Field(default=3000, ge=500)  # clip in the prompt and get_section

    # Retrieval. See ChromaIndex.search.
    default_k: int = Field(default=5, ge=1)  # passages per search

    # Chat rate limit
    rate_limit_requests: int = Field(default=20, ge=1)
    rate_limit_window_s: int = Field(default=60, ge=1)
    chat_turns_per_email_day: int = Field(default=30, ge=1)
    chat_turns_per_process_day: int = Field(default=100, ge=1)

    # Corpus ingest
    download_concurrency: int = Field(default=3, ge=2, le=4)
    download_delay_s: float = Field(default=0.2, ge=0.0)
    user_agent: str = "BCRAMiniRag/0.1 (CAMEX corpus ingest)"

    @model_validator(mode="after")
    def fill_pair_keys(self) -> "Settings":
        """Use the workstation PAIR bearer for the local embedder and the local chat model.

        A missing embedding key makes EMBEDDING_BACKEND=auto write 8-d hash vectors.
        An explicit non-placeholder key, such as a deploy injection, is kept.
        """
        self._fill_pair_key("embedding_api_key", self.embedding_base_url)
        self._fill_pair_key("llm_api_key", self.llm_base_url)
        return self

    def _fill_pair_key(self, field: str, url: str) -> None:
        if not _is_pair_url(url):
            return
        # An explicit key, including an explicit empty string, is left alone.
        # A ${...} placeholder is not a key. An unset key is filled from the file.
        current = str(getattr(self, field))
        if field in self.model_fields_set and not current.startswith("${"):
            return
        key = _read_pair_api_key()
        if key:
            setattr(self, field, key)

    @property
    def dump_dir(self) -> Path:
        return self.data_dir / "bcra" / "current"

    @property
    def index_dir(self) -> Path:
        return self.data_dir / "index"

    @property
    def raw_dir(self) -> Path:
        return self.dump_dir / "raw"

    @property
    def extract_dir(self) -> Path:
        return self.dump_dir / "extract"

    @property
    def manifest_path(self) -> Path:
        return self.dump_dir / "MANIFEST.json"

    @property
    def notes_path(self) -> Path:
        return self.dump_dir / "NOTES.md"


def _is_pair_url(url: str) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    return parsed.port == 8083 and host in {"127.0.0.1", "localhost", "chita-ts"}


def _read_pair_api_key() -> str:
    path = Path.home() / ".config" / "pair" / "api.env"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    for line in lines:
        if line.startswith("PAIR_API_KEY="):
            return line.split("=", 1)[1].strip()
    return ""
