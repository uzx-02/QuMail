"""Enable Gmail History only in the dedicated Windows test candidate."""
import os

os.environ.setdefault("QUMAIL_TEST_GMAIL_HISTORY", "1")
