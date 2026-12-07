from ai_service.app import create_app


def test_donation_forecast_endpoint_is_registered():
    app = create_app({'TESTING': True})

    assert any(rule.rule == '/donation-forecast' for rule in app.url_map.iter_rules())
