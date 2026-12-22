import os
from pathlib import Path

from dotenv import load_dotenv


def load_nextcare_env(root_dir: Path) -> Path | None:
    """Load an explicit env file, otherwise prefer the local Neon-compatible file."""
    selector = os.environ.get("NEXTCARE_ENV_FILE", "").strip()
    if selector:
        candidate = Path(selector)
        env_file = candidate if candidate.is_absolute() else (root_dir / candidate)
    else:
        env_file = root_dir / ".env.local"
        if not env_file.exists():
            env_file = root_dir / ".env"

    if env_file.exists():
        load_dotenv(env_file)
        return env_file
    return None
