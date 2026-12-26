"""Read only the backend credential. Never return its value to the launcher."""
import os
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parents[1] / ".env"
KEY_NAME = "FLOOD_LLM_API_KEY"


def load_llm_key(path=ENV_FILE):
    if os.environ.get(KEY_NAME, "").strip():
        return True
    try:
        from dotenv import dotenv_values
        values = dotenv_values(path, encoding="utf-8-sig", interpolate=False)
    except ImportError:
        import sys
        print("Install python-dotenv or run start_project.ps1 to load the local .env.", file=sys.stderr)
        return False
    except (OSError, UnicodeError):
        return False
    key = (values.get(KEY_NAME) or "").strip()
    if not key or any(char in key for char in ("\n", "\r", "\x00")):
        return False
    os.environ[KEY_NAME] = key
    return True


if __name__ == "__main__":
    # The exit status is the entire interface. No credentials on stdout or argv.
    raise SystemExit(0 if load_llm_key() else 1)
