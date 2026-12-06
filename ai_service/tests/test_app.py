from ai_service.app import create_app


def test_donation_forecast_endpoint_is_not_registered():
    app = create_app({'TESTING': True})

    response = app.test_client().post('/donation-forecast', json={})

    assert response.status_code == 404
    assert response.json['error'] == 'not_found'
