import os


class Config:
    # Every request from the backend must carry this key (header: X-API-Key)
    AI_SERVICE_API_KEY = os.getenv("AI_SERVICE_API_KEY", "")
    SPONSOR_MATCH_MODEL_NAME = os.getenv(
        'SPONSOR_MATCH_MODEL_NAME',
        'sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2',
    )
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
    GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash-lite")
