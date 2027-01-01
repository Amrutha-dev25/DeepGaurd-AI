"""Language model access: provider selection, isolated agent calls and output parsing."""

import os

# LiteLLM otherwise loads any .env it finds into os.environ when imported.
# Set here so it runs before any module in this package can import LiteLLM.
os.environ.setdefault("LITELLM_MODE", "PRODUCTION")
# It also downloads a price list from GitHub when imported, even in offline mode. It contains
# its own copy, and the app uses no prices. (Not in app/__init__.py: the approved tools' fingerprints
# cover that file.)
os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
