import json
from datetime import date

import pytest

from ai_service.app import create_app
from ai_service.app.progress_ai.service import analyze_progress


AS_OF = date(2026, 12, 31)


def student(alias, unusual=False):
    scores = []
    attendance = []
    for month_index, month in enumerate(range(7, 13)):
        scores.append({
            'date': date(2026, month, 15).isoformat(),
            'score': 30 + month_index * 10 if unusual else 70,
        })
        for day in range(1, 6):
            attendance.append({
                'date': date(2026, month, day + 9).isoformat(),
                'status': (
                    'absent' if unusual and day <= 3 else 'present'
                ),
            })
    return {'alias': alias, 'scores': scores, 'attendance': attendance}


def analyze(payload, **config):
    app = create_app({
        'TESTING': True,
        'PROGRESS_GEMINI_ENABLED': False,
        **config,
    })
    with app.app_context():
        return analyze_progress(payload)


def test_score_and_attendance_trends_include_model_inputs_and_date_windows():
    result = analyze({
        'as_of': AS_OF.isoformat(),
        'students': [student('Student A')],
    })

    findings = result['student_findings'][0]['findings']
    assert [finding['method'] for finding in findings] == ['ML trend', 'ML trend']
    score = next(finding for finding in findings if finding['metric'] == 'Score')
    attendance = next(
        finding for finding in findings if finding['metric'] == 'Attendance'
    )
    assert 'Monthly average scores stayed about the same' in score['message']
    assert 'Check the original score records' in score['action']
    assert 'Monthly attendance averaged' in attendance['message']
    assert 'Check that the attendance register is complete and accurate' in attendance['action']
    assert score['date_window'] == {'start': '2026-07-05', 'end': '2026-12-31'}
    assert score['numbers']['observations'] == 6
    assert len(score['numbers']['monthly_values']) == 6
    assert attendance['numbers']['observations'] == 6
    assert attendance['numbers']['monthly_values'][0] == {
        'month': '2026-07',
        'month_label': 'July 2026',
        'recorded_school_days': 5,
        'attended_days': 5,
        'attendance_percent': 100.0,
    }
    assert result['unusual_detection']['ran'] is False


def test_isolation_forest_does_not_run_below_fifteen_eligible_children():
    result = analyze({
        'as_of': AS_OF.isoformat(),
        'students': [
            student(f'Student {chr(ord("A") + index)}')
            for index in range(14)
        ],
    })

    assert result['unusual_detection']['eligible_children'] == 14
    assert result['unusual_detection']['minimum_children'] == 15
    assert result['unusual_detection']['ran'] is False
    assert all(
        finding['method'] != 'Unusual pattern'
        for row in result['student_findings']
        for finding in row['findings']
    )


def test_isolation_forest_flags_an_unusual_child_with_numeric_evidence():
    students = [
        student(f'Student {chr(ord("A") + index)}', unusual=index == 15)
        for index in range(16)
    ]
    result = analyze({'as_of': AS_OF.isoformat(), 'students': students})

    assert result['unusual_detection']['ran'] is True
    unusual = [
        (row, finding)
        for row in result['student_findings']
        for finding in row['findings']
        if finding['method'] == 'Unusual pattern'
    ]
    assert unusual
    row, finding = unusual[0]
    assert row['alias'] == 'Student P'
    assert finding['date_window'] == {'start': '2026-07-05', 'end': '2026-12-31'}
    assert finding['numbers']['eligible_cohort_size'] == 16
    assert 'isolation_forest_score' in finding['numbers']
    assert 'differs from the comparison group' in finding['message']
    assert 'Check the original scores and attendance first' in finding['action']
    assert 'needs staff review' in finding['action']


@pytest.mark.parametrize('bad_payload', [
    {'as_of': '2026-12-31', 'students': [{
        'alias': 'Student A',
        'child_id': 'DEMO-CH-001',
        'scores': [],
        'attendance': [],
    }]},
    {'as_of': '2026-12-31', 'students': [{
        'alias': 'Student 123',
        'scores': [],
        'attendance': [],
    }]},
    {'as_of': '2026-12-31', 'students': [{
        'alias': 'Student A',
        'scores': [{'date': '2026-12-01', 'score': 101}],
        'attendance': [],
    }]},
])
def test_payload_rejects_identity_fields_and_invalid_values(bad_payload):
    app = create_app({
        'TESTING': True,
        'AI_SERVICE_API_KEY': 'bridge-secret',
    })
    response = app.test_client().post(
        '/progress-analysis',
        json=bad_payload,
        headers={'X-API-Key': 'bridge-secret'},
    )
    assert response.status_code == 400


def test_progress_endpoint_requires_internal_api_key():
    app = create_app({'TESTING': True, 'AI_SERVICE_API_KEY': 'bridge-secret'})
    response = app.test_client().post(
        '/progress-analysis',
        json={'as_of': AS_OF.isoformat(), 'students': []},
    )
    assert response.status_code == 401


def test_gemini_is_off_by_default_and_template_uses_computed_aggregates(monkeypatch):
    def unexpected_call(*_args, **_kwargs):
        raise AssertionError('Gemini must remain disabled by default.')

    monkeypatch.setattr('ai_service.app.progress_ai.service.urlopen', unexpected_call)
    result = analyze({
        'as_of': AS_OF.isoformat(),
        'students': [student('Student A')],
    })

    assert result['summary']['source'] == 'template'
    assert 'Monthly score summaries are available for 1 student' in result['summary']['text']
    assert 'group comparison did not run because it needs at least 15 students' in (
        result['summary']['text']
    )
    assert result['summary']['evidence']['children_reviewed'] == 1


def test_gemini_receives_only_anonymous_aggregate_evidence(monkeypatch):
    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, _type, _value, _traceback):
            return False

        def read(self, _limit):
            return json.dumps({
                'candidates': [{
                    'content': {
                        'parts': [{
                            'text': (
                                'The unusual pattern differs from the group and needs '
                                'staff review.'
                            ),
                        }],
                    },
                }],
            }).encode('utf-8')

    def fake_urlopen(request, timeout):
        body = json.loads(request.data.decode('utf-8'))
        prompt = body['contents'][0]['parts'][0]['text']
        assert timeout == 20
        assert 'Student P' in prompt
        assert 'DEMO-CH-001' not in prompt
        assert 'Example Child' not in prompt
        assert 'child_id' not in prompt
        assert 'full_name' not in prompt
        return FakeResponse()

    monkeypatch.setattr('ai_service.app.progress_ai.service.urlopen', fake_urlopen)
    result = analyze(
        {
            'as_of': AS_OF.isoformat(),
            'students': [
                student(f'Student {chr(ord("A") + index)}', unusual=index == 15)
                for index in range(16)
            ],
        },
        PROGRESS_GEMINI_ENABLED=True,
        PROGRESS_GEMINI_API_KEY='progress-secret',
        PROGRESS_GEMINI_MODEL='gemini-2.5-flash-lite',
    )

    assert result['summary']['source'] == 'gemini'
    assert 'needs staff review' in result['summary']['text']


def test_gemini_numeric_output_is_replaced_with_template(monkeypatch):
    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, _type, _value, _traceback):
            return False

        def read(self, _limit):
            return (
                b'{"candidates":[{"content":{"parts":[{"text":"Five students need review."}]}}]}'
            )

    monkeypatch.setattr(
        'ai_service.app.progress_ai.service.urlopen',
        lambda *_args, **_kwargs: FakeResponse(),
    )
    result = analyze(
        {'as_of': AS_OF.isoformat(), 'students': [student('Student A')]},
        PROGRESS_GEMINI_ENABLED=True,
        PROGRESS_GEMINI_API_KEY='progress-secret',
        PROGRESS_GEMINI_MODEL='gemini-2.5-flash-lite',
    )

    assert result['summary']['source'] == 'template_fallback'
    assert 'Five students' not in result['summary']['text']
