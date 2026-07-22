import datetime
import ipaddress
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path

import psycopg
from cryptography import x509
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from psycopg.conninfo import make_conninfo

name = 'grocer-local-proof-' + secrets.token_hex(8)
password = secrets.token_urlsafe(24)
cert_path = Path('.scratch/local-proof-ca.pem').resolve()
key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'localhost')])
now = datetime.datetime.now(datetime.timezone.utc)
cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(x509.SubjectAlternativeName([x509.DNSName('localhost'), x509.IPAddress(ipaddress.ip_address('127.0.0.1'))]), critical=False)
        .sign(key, hashes.SHA256()))
cert_bytes = cert.public_bytes(serialization.Encoding.PEM)
key_bytes = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
cert_path.write_bytes(cert_bytes)
started = False
try:
    subprocess.run(['docker', 'run', '--detach', '--rm', '--name', name, '--tmpfs', '/var/lib/postgresql/data', '-p', '127.0.0.1::5432', '-e', 'POSTGRES_PASSWORD=' + password, 'postgres:16-alpine'], check=True, capture_output=True)
    started = True
    port = subprocess.check_output(['docker', 'port', name, '5432/tcp'], text=True).strip().rsplit(':', 1)[1]
    dsn = make_conninfo(host='127.0.0.1', port=port, user='postgres', password=password, dbname='postgres')
    for attempt in range(60):
        try:
            connection = psycopg.connect(dsn)
            break
        except psycopg.OperationalError:
            time.sleep(0.5)
    else:
        raise RuntimeError('Disposable database did not start')
    with connection:
        connection.execute(Path('migrations/pending_credentials.sql').read_text())
        connection.execute(Path('migrations/whatsapp_linking.sql').read_text())
    for filename, contents in [('server.crt', cert_bytes), ('server.key', key_bytes)]:
        subprocess.run(['docker', 'exec', '-i', name, 'sh', '-c', 'cat > /tmp/' + filename], input=contents, check=True, capture_output=True)
    subprocess.run(['docker', 'exec', name, 'sh', '-c', 'chown postgres:postgres /tmp/server.crt /tmp/server.key && chmod 600 /tmp/server.key'], check=True, capture_output=True)
    with psycopg.connect(dsn, autocommit=True) as connection:
        connection.execute("ALTER SYSTEM SET ssl_cert_file = '/tmp/server.crt'")
        connection.execute("ALTER SYSTEM SET ssl_key_file = '/tmp/server.key'")
        connection.execute("ALTER SYSTEM SET ssl = 'on'")
        connection.execute('SELECT pg_reload_conf()')
    secure_dsn = make_conninfo(dsn, sslmode='verify-full', sslrootcert=str(cert_path))
    for attempt in range(30):
        try:
            with psycopg.connect(secure_dsn) as connection:
                assert connection.pgconn.ssl_in_use
            break
        except psycopg.OperationalError:
            time.sleep(0.5)
    else:
        raise RuntimeError('Disposable database TLS did not start')
    env = os.environ.copy()
    env['DATABASE_URL'] = secure_dsn
    env['SWIGGY_PENDING_ENCRYPTION_KEY'] = Fernet.generate_key().decode()
    env['SWIGGY_PENDING_CLEANUP_VERIFIED'] = 'true'
    print('Disposable local database ready; it will be removed when the login process ends.', flush=True)
    subprocess.run([sys.executable, 'local_sign_in.py'], env=env, check=True)
finally:
    if started:
        subprocess.run(['docker', 'rm', '-f', name], check=True, capture_output=True)
        print('Disposable database removed.', flush=True)
