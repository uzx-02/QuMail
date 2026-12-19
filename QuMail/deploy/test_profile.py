"""Keep relative legacy credential paths inside the portable test profile."""
import os
from pathlib import Path

profile = Path(os.environ["LOCALAPPDATA"]) / "QuMail-Test"
profile.mkdir(parents=True, exist_ok=True)
os.chdir(profile)
os.environ["QUMAIL_DATA_DIR"] = str(profile)
