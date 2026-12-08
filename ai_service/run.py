import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / '.env')

from ai_service.app import create_app
from ai_service.app.sponsor_matching.service import (
    MatchingModelUnavailable,
    preload_sponsor_matching_model,
)

app = create_app()


def _warm_sponsor_matching_model():
    model_name = app.config.get('SPONSOR_MATCH_MODEL_NAME')
    app.logger.info('Loading sponsor matching model %s before serving requests.', model_name)
    with app.app_context():
        try:
            preload_sponsor_matching_model(model_name)
        except MatchingModelUnavailable:
            app.logger.exception(
                'Sponsor matching model could not be loaded during startup. '
                'Matching requests will return an error until the model is available.'
            )
        else:
            app.logger.info('Sponsor matching model is ready.')


if __name__ == "__main__":
    debug = os.getenv("FLASK_ENV") == "development"
    # Flask's debug reloader starts a child process. Warm only in that serving
    # process so the parent does not load a second copy of the model.
    if not debug or os.getenv('WERKZEUG_RUN_MAIN') == 'true':
        _warm_sponsor_matching_model()
    port = int(os.getenv("AI_SERVICE_PORT", "5000"))
    app.run(host="127.0.0.1", port=port, debug=debug)
