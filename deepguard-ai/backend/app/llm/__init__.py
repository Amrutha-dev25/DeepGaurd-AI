"""Language model access: provider selection, isolated agent calls and output parsing."""

import os

# LiteLLM otherwise loads any .env it finds into os.environ when imported.
# Set here so it runs before any module in this package can import LiteLLM.
os.environ.setdefault("LITELLM_MODE", "PRODUCTION")
