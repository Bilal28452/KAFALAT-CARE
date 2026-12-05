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
    PROGRESS_GEMINI_ENABLED = os.getenv(
        'PROGRESS_GEMINI_ENABLED', ''
    ).strip().lower() in {'1', 'true', 'yes', 'on'}
    PROGRESS_GEMINI_API_KEY = os.getenv('PROGRESS_GEMINI_API_KEY', '')
    PROGRESS_GEMINI_MODEL = os.getenv(
        'PROGRESS_GEMINI_MODEL', 'gemini-2.5-flash-lite'
    )
