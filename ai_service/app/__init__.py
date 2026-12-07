from flask import Flask, jsonify

from .config import Config


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)

    from .routes.system import bp as system_bp
    from .routes.health_pattern import bp as health_pattern_bp
    from .donation_forecast import bp as donation_forecast_bp
    from .sponsor_matching import bp as sponsor_matching_bp
    from .staff import bp as staff_assignment_bp
    from ai_service.chatbot.routes import bp as chatbot_bp
    from ai_service.chatbot.document_summarization.routes import bp as document_summarization_bp
    from .progress_ai import bp as progress_ai_bp
    from .risk_scoring import bp as risk_scoring_bp

    app.register_blueprint(system_bp)
    app.register_blueprint(health_pattern_bp)
    app.register_blueprint(donation_forecast_bp)
    app.register_blueprint(sponsor_matching_bp)
    app.register_blueprint(staff_assignment_bp)
    app.register_blueprint(chatbot_bp)
    app.register_blueprint(document_summarization_bp)
    app.register_blueprint(progress_ai_bp)
    app.register_blueprint(risk_scoring_bp)

    @app.errorhandler(404)
    def not_found(_e):
        return jsonify(error="not_found", message="Endpoint does not exist"), 404

    @app.errorhandler(500)
    def server_error(_e):
        return jsonify(error="server_error", message="The AI service encountered an error"), 500

    return app
