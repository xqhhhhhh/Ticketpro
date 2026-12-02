from io import BytesIO

from fastapi.testclient import TestClient
from PIL import Image

from server.app import create_app
from server.config import Settings
from server.guide_editor import CLEANER, GuideFragment

PUBLIC = '/commerce/api/help/ticketlink'
ADMIN = '/commerce/api/admin/ticketlink'
AUTH = {'Authorization': 'Bearer test-guide-admin'}


def test_guide_video_preserves_the_media_id_without_external_sources():
    video_id = 'a' * 64
    clean = CLEANER.clean(
        f'<figure><video data-guide-video="{video_id}" aria-label="安装演示" autoplay'
        ' src="https://example.com/video.mp4"><source src="https://example.com/other.mp4">'
        '</video><figcaption>安装演示</figcaption></figure>'
    )
    assert clean == (
        f'<figure><video data-guide-video="{video_id}" aria-label="安装演示"></video>'
        '<figcaption>安装演示</figcaption></figure>'
    )
    assert GuideFragment(f'<video data-guide-video="{video_id}"></video>').has_content
    invalid = CLEANER.clean('<video data-guide-video="../video"></video>')
    assert not GuideFragment(invalid).has_content


def test_guide_editor_accepts_static_jpeg_uploads(tmp_path):
    settings = Settings(db=str(tmp_path / 'guide.sqlite3'), admin_key='test-guide-admin', tutorials='')
    client = TestClient(create_app(settings))
    photo = BytesIO()
    Image.new('RGB', (12, 8), 'blue').save(photo, format='JPEG')

    upload = client.post(ADMIN + '/images', content=photo.getvalue(), headers=AUTH)
    assert upload.status_code == 200
    preview = client.get(ADMIN + '/images/' + upload.json()['id'], headers=AUTH)
    assert preview.status_code == 200
    assert preview.headers['content-type'] == 'image/webp'
    with Image.open(BytesIO(preview.content)) as image:
        assert image.size == (12, 8)


def test_ticketlink_draft_image_and_publication_lifecycle(tmp_path):
    settings = Settings(db=str(tmp_path / 'guide.sqlite3'), admin_key='test-guide-admin',
                        dashboard_key='test-order-dashboard', tutorials='')
    client = TestClient(create_app(settings))
    assert client.get(PUBLIC).json() == {'html': None}
    assert client.get(ADMIN).status_code == 401
    assert client.get(ADMIN, headers={'Authorization': 'Bearer test-order-dashboard'}).status_code == 401

    source = BytesIO()
    Image.new('RGB', (5, 5), 'blue').save(source, format='PNG')
    assert client.post(ADMIN + '/images', content=source.getvalue()).status_code == 401
    invalid = client.post(ADMIN + '/images', content=b'not an image', headers=AUTH)
    assert invalid.status_code == 422
    image = client.post(ADMIN + '/images', content=source.getvalue(), headers=AUTH)
    assert image.status_code == 200
    image_id = image.json()['id']
    assert client.get(PUBLIC + '/images/' + image_id).status_code == 404
    assert client.get(ADMIN + '/images/' + image_id).status_code == 401
    preview = client.get(ADMIN + '/images/' + image_id, headers=AUTH)
    assert preview.headers['content-type'] == 'image/webp'

    content = f'<h2 id="section">教程</h2><img data-guide-image="{image_id}" alt="图解">'
    content += '<iframe src="https://example.com"></iframe><p style="color:red;position:fixed">说明</p>'
    saved = client.post(ADMIN + '/draft', json={'revision': 0, 'html': content}, headers=AUTH)
    assert saved.status_code == 200
    draft = saved.json()
    assert draft['revision'] == 1
    assert '<iframe' not in draft['html']
    assert 'position' not in draft['html']
    assert 'color:red' in draft['html']
    assert client.get(PUBLIC).json() == {'html': None}
    assert client.post(ADMIN + '/publish', json={'revision': 0}, headers=AUTH).status_code == 409
    assert client.post(ADMIN + '/publish', json={'revision': 1}).status_code == 401
    assert client.post(ADMIN + '/publish', json={'revision': 1}, headers=AUTH).status_code == 200
    assert client.get(PUBLIC).json()['html'] == draft['html']
    assert client.get(PUBLIC + '/images/' + image_id).content == preview.content

    new_draft = client.post(ADMIN + '/draft', json={'revision': 1, 'html': '<p>新草稿</p>'}, headers=AUTH)
    assert new_draft.json()['revision'] == 2
    assert client.get(PUBLIC).json()['html'] == draft['html']
    assert client.post(ADMIN + '/publish', json={'revision': 2}, headers=AUTH).status_code == 200
    assert client.get(PUBLIC).json()['html'] == '<p>新草稿</p>'
    assert client.get(PUBLIC + '/images/' + image_id).status_code == 404


def test_configured_guide_password_is_separate_and_rate_limited(tmp_path):
    from hashlib import scrypt

    salt = bytes(range(16))
    expected = scrypt(b'guide-test-password', salt=salt, n=2**14, r=8, p=1, dklen=32)
    settings = Settings(db=str(tmp_path / 'guide.sqlite3'), admin_key='test-guide-admin',
                        guide_password_hash=f'{salt.hex()}:{expected.hex()}', tutorials='')
    client = TestClient(create_app(settings))
    guide = {'Authorization': 'Bearer guide-test-password'}
    assert client.get(ADMIN, headers=AUTH).status_code == 401
    assert client.get(ADMIN, headers=guide).status_code == 200
    assert client.get('/commerce/api/admin/summary', headers=guide).status_code == 401
    assert client.get('/commerce/api/admin/summary', headers=AUTH).status_code == 200
    for _ in range(6):
        assert client.get(ADMIN, headers=AUTH).status_code == 401
    assert client.get(ADMIN, headers=guide).status_code == 429


def test_shared_editor_keeps_guides_separate_and_migrates_existing_ticketlink(tmp_path):
    import sqlite3

    path = tmp_path / 'guide.sqlite3'
    with sqlite3.connect(path) as db:
        db.executescript("""
          CREATE TABLE ticketlink_guide (id INTEGER PRIMARY KEY, draft_html TEXT, revision INTEGER,
              published_html TEXT, published_revision INTEGER, published_at TEXT);
          INSERT INTO ticketlink_guide VALUES (1, '<p>旧草稿</p>', 5, '<p>旧教程</p>', 4, '2026-11-23');
          CREATE TABLE ticketlink_guide_images (id TEXT PRIMARY KEY, data BLOB, published INTEGER);
        """)
    settings = Settings(db=str(path), admin_key='test-guide-admin', tutorials='')
    client = TestClient(create_app(settings))
    guides = '/commerce/api/admin/guides'
    melon = '/commerce/api/help/melon'
    assert client.get(guides).status_code == 401
    assert {'ticketlink', 'melon'} <= {item['slug'] for item in client.get(guides, headers=AUTH).json()['guides']}
    assert client.get(PUBLIC).json()['html'] == '<p>旧教程</p>'
    assert client.get(guides + '/ticketlink', headers=AUTH).json()['revision'] == 5

    saved = client.post(guides + '/melon/draft', headers=AUTH, json={'revision': 0, 'html': '<p>Melon 教程</p>'})
    assert saved.json()['revision'] == 1
    assert client.get(melon).json() == {'html': None}
    assert client.post(guides + '/melon/publish', headers=AUTH, json={'revision': 1}).status_code == 200
    assert client.get(melon).json()['html'] == '<p>Melon 教程</p>'
    assert client.get(PUBLIC).json()['html'] == '<p>旧教程</p>'

    new_client = TestClient(create_app(settings))
    assert new_client.get(melon).json()['html'] == '<p>Melon 教程</p>'
    assert new_client.get('/commerce/api/help/nonexistent').status_code == 404


def test_archive_replacement_stays_private_until_publication(tmp_path, monkeypatch):
    from server.guide_archives import RETIRE_GRACE, GuideArchives, clean_retired_archives
    from server.store import ShopError, Store

    clock = 1000
    monkeypatch.setattr('server.guide_archives.time', lambda: clock)
    monkeypatch.setattr(GuideArchives, 'presign_upload', lambda self, key, size: 'https://storage.invalid/' + key)
    monkeypatch.setattr(GuideArchives, 'verify', lambda self, key, size: None)
    monkeypatch.setattr(GuideArchives, 'presign_download',
                        lambda self, key, filename: 'https://storage.invalid/' + key)
    settings = Settings(db=str(tmp_path / 'guide.sqlite3'), admin_key='test-guide-admin', tutorials='')
    store = Store(settings.db)
    client = TestClient(create_app(settings))
    admin = '/commerce/api/admin/guides/ticketlink'
    other = '/commerce/api/admin/guides/yes24'
    payload = {'filename': '安装包.zip', 'size': 100}
    assert client.post(admin + '/archives', json=payload).status_code == 401
    assert client.post(admin + '/archives', json={**payload, 'filename': '../x.zip'}, headers=AUTH).status_code == 422

    def begin():
        result = client.post(admin + '/archives', json=payload, headers=AUTH)
        assert result.status_code == 200
        assert result.json()['headers']['If-None-Match'] == '*'
        return result.json()['id']

    def save(archive, revision, archive_date, path=admin, extra=''):
        content = f'<a data-guide-archive="{archive}" data-guide-archive-date="{archive_date}">ZIP</a>'
        return client.post(path + '/draft', json={'revision': revision, 'html': content + extra}, headers=AUTH)

    retained = begin()
    assert client.post(f'{admin}/archives/{retained}/complete', headers=AUTH).status_code == 200
    retained_link = f'<a data-guide-archive="{retained}" data-guide-archive-date="2026-11-20">Second ZIP</a>'
    for index, archive_date in enumerate(('2026-11-29', '2026-11-30')):
        archive = begin()
        endpoint = admin + '/archives/' + archive
        public = PUBLIC + '/archives/' + archive
        assert save(archive, index, archive_date).status_code == 422
        assert client.get(endpoint, headers=AUTH).status_code == 404
        assert client.post(endpoint + '/complete', headers=AUTH).status_code == 200
        assert client.post(endpoint + '/complete', headers=AUTH).status_code == 200
        assert client.get(endpoint).status_code == 401
        assert client.get(endpoint, headers=AUTH).status_code == 200
        assert save(archive, index, '2026-02-31').status_code == 422
        assert save(archive, 0, archive_date, path=other).status_code == 422
        assert save(archive, index, archive_date, extra=retained_link).status_code == 200
        assert client.get(public, follow_redirects=False).status_code == 404
        if index:
            assert client.get(previous, follow_redirects=False).status_code == 307
            assert '2026-11-29' in client.get(PUBLIC).json()['html']
        assert client.post(admin + '/publish', json={'revision': index + 1}, headers=AUTH).status_code == 200
        assert client.get(public, follow_redirects=False).status_code == 307
        assert archive_date in client.get(PUBLIC).json()['html']
        if index:
            assert client.get(previous, follow_redirects=False).status_code == 404
            assert save(previous.rsplit('/', 1)[-1], index + 1, archive_date).status_code == 422
        else:
            retired = archive
        previous = public

    calls = []

    def delete(_storage, key):
        calls.append(key)
        if len(calls) == 1:
            raise ShopError('temporary_error', 503)

    monkeypatch.setattr(GuideArchives, 'delete', delete)
    storage = GuideArchives(settings)
    assert clean_retired_archives(store, storage) == {'deleted': 0, 'failed': 0}
    clock += RETIRE_GRACE
    assert clean_retired_archives(store, storage) == {'deleted': 0, 'failed': 1}
    assert clean_retired_archives(store, storage) == {'deleted': 1, 'failed': 0}
    assert clean_retired_archives(store, storage) == {'deleted': 0, 'failed': 0}
    assert calls == [f'ticketlink/{retired}.zip'] * 2
    assert client.get(f'{PUBLIC}/archives/{retained}', follow_redirects=False).status_code == 307
    assert client.get(previous, follow_redirects=False).status_code == 307
