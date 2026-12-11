import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / '.env')

from ai_service.app import create_app

app = create_app()


if __name__ == "__main__":
    debug = os.getenv("FLASK_ENV") == "development"
    # Load optional large models only when their feature is requested. Keeping
    # startup independent of Hugging Face/network availability makes chat and
    # the rest of the API available immediately after each restart.
    port = int(os.getenv("AI_SERVICE_PORT", "5000"))
    app.run(host="127.0.0.1", port=port, debug=debug)
