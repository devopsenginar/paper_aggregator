"""Subscription recipient ownership and safe HTML email presentation."""
from app.email_content import confirmation_content, digest_content
from app.search.types import Paper, SearchQuery
from tests.test_search import api_client


def test_html_digest_contains_metadata_and_escapes_untrusted_text():
    paper = Paper(title='<script>bad</script> Research', authors=['Ada Lovelace'],
        abstract='A useful abstract. ' * 80, year=2026, citation_count=12, citation_source='openalex',
        open_access=True, open_access_url='https://example.org/paper', url='javascript:alert(1)',
        source='openalex', source_id='W1', source_urls={'openalex': 'https://openalex.org/W1'})
    content = digest_content('Cloud research', SearchQuery(q='cloud computing'), [paper] * 20,
        'http://localhost:5100/notifications/unsubscribe/test', 'http://localhost:5100')
    assert '<script>' not in content['html']
    assert '&lt;script&gt;' in content['html']
    assert 'javascript:' not in content['html']
    for value in ['Ada Lovelace', '12 citations', 'OpenAlex', 'Open access', 'A useful abstract.', 'Unsubscribe']:
        assert value in content['html']
    assert '20 new papers' in content['subject']
    assert 'cloud+computing' in content['html']
    assert len(content['html'].encode()) < 100_000
    assert 'Ada Lovelace' in content['text']


def test_confirmation_uses_branded_html_and_preserves_double_opt_in():
    content = confirmation_content('Cloud & AI', 'http://localhost:5100/notifications/confirm/example')
    assert 'Cloud &amp; AI' in content['html']
    assert 'Confirm email updates' in content['html']
    assert '/notifications/confirm/example' in content['html']
    assert 'ignore this email' in content['text']


def test_custom_subscription_email_does_not_change_profile(api_client):
    client, app, _ = api_client
    invalid = client.post('/api/saved-searches', json={'name': 'Invalid', 'query': {'q': 'cloud'}, 'email': 'bad-address', 'email_consent': True})
    assert invalid.status_code == 422
    created = client.post('/api/saved-searches', json={'name': 'Cloud', 'query': {'q': 'cloud'}, 'email': 'Other@Example.com', 'email_consent': True})
    assert created.status_code == 201 and created.json()['email_enabled'] is True
    sid = created.json()['id']
    assert client.get('/api/users/1').json()['email'] == 'reader@example.com'
    record = client.get('/api/saved-searches').json()[0]
    assert record['email'] == 'other@example.com' and record['enabled']
    with app.state.search.store.connect() as db:
        row = db.execute('SELECT token,follows_account_email FROM subscriptions WHERE id=?', (sid,)).fetchone()
    assert row['follows_account_email'] == 0
    assert client.post('/notifications/confirm/' + row['token']).status_code == 200
    assert client.get('/api/saved-searches').json()[0]['enabled'] == 1
    assert client.post('/api/saved-searches/' + sid + '/pause').status_code == 204
    assert client.get('/api/saved-searches').json()[0]['enabled'] == 0
    client.post('/api/users', json={'username': 'other-reader', 'email': 'another@example.com', 'password': 'secure-password'})
    assert client.post('/api/saved-searches/' + sid + '/confirm').status_code == 404


def test_follow_sends_research_immediately_without_email_confirmation(api_client):
    import httpx
    client, app, _ = api_client
    notifier = app.state.notifications
    notifier.enabled, notifier.key, notifier.sender = True, 'fake-key', 'test@example.com'
    messages = []
    async def fake_post(*args, **kwargs):
        messages.append(kwargs['json'])
        return httpx.Response(200, request=httpx.Request('POST', 'https://api.resend.com/emails'), json={'id': 'test'})
    notifier.client.post = fake_post
    payload = {'name': 'My research', 'query': {'q': 'research'}, 'email': 'reader@example.com', 'email_consent': True}
    response = client.post('/api/saved-searches', json=payload)
    assert response.status_code == 201
    assert response.json()['email_enabled'] is True
    assert response.json()['digest_sent'] is True
    assert len(messages) == 1
    assert 'new papers' in messages[0]['subject']
    assert 'Useful research abstract.' in messages[0]['html']
    assert '/notifications/confirm/' not in messages[0]['html']
    assert 'List-Unsubscribe' in messages[0]['headers']
    again = client.post('/api/saved-searches', json=payload)
    assert again.json()['id'] == response.json()['id']
    assert len(messages) == 1
    assert again.json()['delivery']['reason'] == 'recently_sent'
