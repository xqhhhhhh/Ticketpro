import os
from dataclasses import dataclass
from pathlib import Path

from .tutorials import DEFAULT_PATH as TUTORIALS_PATH

ROOT = Path(__file__).resolve().parent


@dataclass
class Settings:
    db: str = str(ROOT / 'data/shop.sqlite3')
    catalog: str = str(ROOT / 'catalog.json')
    pid: str = ''
    key: str = ''
    cid: str = ''
    site_url: str = ''
    api_url: str = ''
    admin_key: str = ''
    dashboard_key: str = ''
    guide_password_hash: str = ''
    demo: bool = False
    origins: tuple = ()
    trusted_proxy: bool = False
    tutorials: str = TUTORIALS_PATH
    r2_archive_endpoint: str = ''
    r2_archive_bucket: str = ''
    r2_archive_access_key_id: str = ''
    r2_archive_secret_access_key: str = ''

    @classmethod
    def from_env(cls):
        return cls(db=os.getenv('TICKETPRO_DB', cls.db),
                   catalog=os.getenv('TICKETPRO_CATALOG', cls.catalog),
                   pid=os.getenv('ZPAY_PID', ''), key=os.getenv('ZPAY_KEY', ''), cid=os.getenv('ZPAY_CID', ''),
                   site_url=os.getenv('TICKETPRO_SITE_URL', '').rstrip('/'),
                   api_url=os.getenv('TICKETPRO_API_URL', '').rstrip('/'),
                   admin_key=os.getenv('TICKETPRO_ADMIN_KEY', ''),
                   guide_password_hash=os.getenv('TICKETPRO_GUIDE_PASSWORD_HASH', ''),
                   dashboard_key=os.getenv('TICKETPRO_DASHBOARD_KEY', ''), demo=os.getenv('TICKETPRO_DEMO') == '1',
                   origins=tuple(filter(None, os.getenv('TICKETPRO_ORIGINS', '').split(','))),
                   trusted_proxy=os.getenv('TICKETPRO_TRUST_LOOPBACK_PROXY') == '1',
                   tutorials=os.getenv('TICKETPRO_TUTORIALS', TUTORIALS_PATH),
                   r2_archive_endpoint=os.getenv('TICKETPRO_R2_ARCHIVE_ENDPOINT', ''),
                   r2_archive_bucket=os.getenv('TICKETPRO_R2_ARCHIVE_BUCKET', ''),
                   r2_archive_access_key_id=os.getenv('TICKETPRO_R2_ARCHIVE_ACCESS_KEY_ID', ''),
                   r2_archive_secret_access_key=os.getenv('TICKETPRO_R2_ARCHIVE_SECRET_ACCESS_KEY', ''))
