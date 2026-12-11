"""Create a local VAPID keypair and configure it in the repository .env."""
import base64
import os

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Generate local Web Push VAPID keys and configure the project .env.'

    def handle(self, *args, **options):
        secret_dir = settings.REPO_ROOT / '.secrets'
        secret_dir.mkdir(parents=True, exist_ok=True)
        private_path = secret_dir / 'web-push-vapid.pem'

        if private_path.exists():
            private_key = serialization.load_pem_private_key(private_path.read_bytes(), password=None)
            if (
                not isinstance(private_key, ec.EllipticCurvePrivateKey)
                or private_key.curve.name != 'secp256r1'
            ):
                raise ValueError('Existing VAPID key must use the P-256 elliptic curve.')
        else:
            private_key = ec.generate_private_key(ec.SECP256R1())
            pem = private_key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
            private_path.write_bytes(pem)
            try:
                os.chmod(private_path, 0o600)
            except OSError:
                pass

        public_numbers = private_key.public_key().public_numbers()
        public_bytes = (
            b'\x04'
            + public_numbers.x.to_bytes(32, 'big')
            + public_numbers.y.to_bytes(32, 'big')
        )
        public_key = base64.urlsafe_b64encode(public_bytes).rstrip(b'=').decode('ascii')

        env_path = settings.REPO_ROOT / '.env'
        existing_lines = env_path.read_text(encoding='utf-8').splitlines() if env_path.exists() else []
        existing_values = {
            line.partition('=')[0].strip(): line.partition('=')[2].strip()
            for line in existing_lines
            if '=' in line and not line.lstrip().startswith('#')
        }
        values = {
            'WEB_PUSH_VAPID_PUBLIC_KEY': public_key,
            'WEB_PUSH_VAPID_PRIVATE_KEY': '.secrets/web-push-vapid.pem',
            'WEB_PUSH_VAPID_SUBJECT': existing_values.get('WEB_PUSH_VAPID_SUBJECT') or 'mailto:admin@kafalatcare.local',
        }
        found = set()
        updated_lines = []
        for line in existing_lines:
            key = line.partition('=')[0].strip()
            if key in values:
                updated_lines.append(f'{key}={values[key]}')
                found.add(key)
            else:
                updated_lines.append(line)
        for key, value in values.items():
            if key not in found:
                updated_lines.append(f'{key}={value}')
        env_path.write_text('\n'.join(updated_lines).rstrip() + '\n', encoding='utf-8')
        self.stdout.write(self.style.SUCCESS('Local VAPID keys are ready in .env and .secrets/. Restart Django to load them.'))
