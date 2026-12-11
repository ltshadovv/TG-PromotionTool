import os
from pathlib import Path
from dotenv import load_dotenv

# Base paths
BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / "data"
TEMPLATES_DIR = DATA_DIR / "templates"
DB_PATH = DATA_DIR / "automation.db"
SESSION_PATH = DATA_DIR / "session"

# Ensure directories exist
DATA_DIR.mkdir(exist_ok=True)
TEMPLATES_DIR.mkdir(exist_ok=True)

# Load environment variables
load_dotenv(BASE_DIR / ".env")

# Telegram credentials
API_ID = os.getenv("API_ID")
API_HASH = os.getenv("API_HASH")
PHONE = os.getenv("PHONE")  # optional

# Defaults
DEFAULT_DELAY = 3.0          # seconds between messages
DEFAULT_RANDOM_DELAY = (2.0, 6.0)
MAX_RECIPIENTS_PER_BATCH = 50

# App
APP_TITLE = "LT Message Automation"
APP_ICON = "📨"
VERSION = "1.0.0"
