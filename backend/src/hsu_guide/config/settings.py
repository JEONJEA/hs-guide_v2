from dataclasses import dataclass, field
from pathlib import Path
import os
import re
from urllib.parse import urlsplit
import yaml
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[4]
BACKEND_ROOT = PROJECT_ROOT / "backend"


def expand(value):
    if isinstance(value, dict):
        return {k: expand(v) for k, v in value.items()}
    if isinstance(value, list):
        return [expand(v) for v in value]
    if isinstance(value, str):
        m = re.fullmatch(r"\$\{([^:}]+):([^}]*)}", value)
        if m:
            return yaml.safe_load(os.environ.get(m[1], m[2]))
    return value


@dataclass
class Settings:
    db_url: str = "postgresql://127.0.0.1:5433/hsu_guide_v2"
    db_username: str = "hsu_guide"
    db_password: str = field(default="hsu_guide", repr=False)
    api_key: str = field(default="", repr=False)
    chat_model: str = "gpt-6-luna"
    embedding_model: str = "text-embedding-3-small"
    dimensions: int = 1536
    top_k: int = 5
    min_score: float = 0.3
    max_completion_tokens: int = 3000
    semester_weeks: int = 15
    max_tokens: int = 800
    overlap_tokens: int = 80
    algorithm_version: str = "heading-paragraph-v4"
    embedding_batch_size: int = 64
    embedding_max_attempts: int = 3
    embedding_retry_initial: float = 0.5
    embedding_retry_multiplier: float = 2.0
    embedding_retry_max: float = 3.0
    departments: list = field(default_factory=list)
    department_aliases: list = field(default_factory=list)
    allowed_hosts: set = field(default_factory=set)
    db_validate_on_start: bool = True
    # Off unless loaded from configuration, so directly constructed test settings never scan docs/pdf.
    auto_sync_enabled: bool = False
    pdf_dir: Path = PROJECT_ROOT / "docs/pdf"
    metadata_manifest: Path = PROJECT_ROOT / "docs/document-metadata.yaml"
    auto_metadata_enabled: bool = True
    default_source_url: str = "https://www.hs.ac.kr/"

    @classmethod
    def load(cls, env_file=None):
        load_dotenv(env_file or PROJECT_ROOT / ".env", override=False)
        raw = expand(yaml.safe_load(Path(__file__).with_name("defaults.yaml").read_text(encoding="utf-8")))
        h = raw["hsu"]

        def project_path(value):
            path = Path(str(value))
            return path if path.is_absolute() else PROJECT_ROOT / path

        def seconds(value):
            s = str(value)
            return float(s[:-2]) / 1000 if s.endswith("ms") else float(s.rstrip("s"))

        obj = cls(
            db_url=os.getenv("HSU_DB_URL", cls.db_url).removeprefix("jdbc:"),
            db_username=os.getenv("HSU_DB_USERNAME", cls.db_username),
            db_password=os.getenv("HSU_DB_PASSWORD", "hsu_guide"),
            api_key=os.getenv("OPENAI_API_KEY", ""),
            chat_model=os.getenv("HSU_OPENAI_CHAT_MODEL", cls.chat_model),
            embedding_model=os.getenv("HSU_OPENAI_EMBEDDING_MODEL", cls.embedding_model),
            dimensions=int(h["embedding"]["dimensions"]),
            top_k=int(h["retrieval"]["top-k"]),
            min_score=float(h["retrieval"]["min-score"]),
            max_completion_tokens=int(h["chat"]["max-completion-tokens"]),
            semester_weeks=int(h["attendance"]["semester-weeks"]),
            max_tokens=int(h["chunking"]["max-tokens"]),
            overlap_tokens=int(h["chunking"]["overlap-tokens"]),
            algorithm_version=h["chunking"]["algorithm-version"],
            embedding_batch_size=int(h["ingestion"]["embedding-batch-size"]),
            embedding_max_attempts=int(h["ingestion"]["embedding-max-attempts"]),
            embedding_retry_initial=seconds(h["ingestion"]["embedding-retry-initial-interval"]),
            embedding_retry_multiplier=float(h["ingestion"]["embedding-retry-multiplier"]),
            embedding_retry_max=seconds(h["ingestion"]["embedding-retry-max-interval"]),
            departments=h["retrieval"]["departments"],
            department_aliases=h["retrieval"]["department-aliases"],
            allowed_hosts={x.strip().lower() for x in h["links"]["allowed-hosts"].split(",")},
            db_validate_on_start=os.getenv("HSU_DB_VALIDATE_ON_START", "true").lower() == "true",
            auto_sync_enabled=bool(h["ingestion"]["auto-sync-enabled"]),
            pdf_dir=project_path(h["ingestion"]["pdf-dir"]),
            metadata_manifest=project_path(h["ingestion"]["metadata-manifest"]),
            auto_metadata_enabled=bool(h["ingestion"]["auto-metadata-enabled"]),
            default_source_url=str(h["ingestion"]["default-source-url"]).strip(),
        )
        if not 1 <= obj.top_k <= 100 or not -1 <= obj.min_score <= 1:
            raise ValueError("Invalid retrieval limits")
        if obj.dimensions != 1536:
            raise ValueError(
                "This schema requires vector(1536); migrate and reindex before changing dimensions"
            )
        if not 1 <= obj.semester_weeks <= 52 or not 0 <= obj.overlap_tokens < obj.max_tokens:
            raise ValueError("Invalid attendance or chunk configuration")
        if obj.embedding_batch_size < 1 or obj.embedding_max_attempts < 1:
            raise ValueError("Invalid embedding batch/retry configuration")
        url = urlsplit(obj.default_source_url)
        if url.scheme.lower() not in ("http", "https") or not url.hostname:
            raise ValueError("Invalid default source URL for extracted document metadata")
        return obj
