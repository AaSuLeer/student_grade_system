"""Create a local CA and a LAN HTTPS server certificate.

The certificate does not bind a port. It only covers DNS names and IP
addresses used in the browser URL, for example:

    https://student-grade.local:8443
    https://10.162.236.233:8443
"""

import argparse
import ipaddress
import os
import secrets
import socket
import stat
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


ROOT = Path(__file__).resolve().parents[1]
CERT_DIR = ROOT / "certs"
ENV_PATH = ROOT / ".env"
WEAK_SECRETS = {
    "",
    "dev-secret-change-me",
    "local-dev-secret",
    "<generate-a-strong-random-secret>",
}


def _write_private_key(path, key):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    try:
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass


def _write_public_cert(path, cert):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))


def _load_or_create_ca(rotate):
    key_path = CERT_DIR / "lan-ca.key"
    cert_path = CERT_DIR / "lan-ca.crt"
    if not rotate and key_path.exists() and cert_path.exists():
        key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
        cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
        return key, cert

    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    now = datetime.now(timezone.utc)
    name = x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Student Grade System LAN"),
            x509.NameAttribute(NameOID.COMMON_NAME, "Student Grade System LAN CA"),
        ]
    )
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                key_encipherment=False,
                content_commitment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(key.public_key()),
            critical=False,
        )
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(key.public_key()),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    _write_private_key(key_path, key)
    _write_public_cert(cert_path, cert)
    return key, cert


def _unique_sans(items):
    seen = set()
    unique = []
    for item in items:
        key = item.value if hasattr(item, "value") else str(item)
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique


def _create_san_list(server_name, hostname, lan_ips):
    sans = [
        x509.DNSName(server_name),
        x509.DNSName(hostname),
        x509.DNSName("localhost"),
        x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
    ]
    for lan_ip in lan_ips:
        sans.append(x509.IPAddress(ipaddress.ip_address(lan_ip)))
    return _unique_sans(sans)


def _create_server_certificate(ca_key, ca_cert, hostname, san_list):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = datetime.now(timezone.utc)
    subject = x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Student Grade System LAN"),
            x509.NameAttribute(NameOID.COMMON_NAME, hostname),
        ]
    )
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=397))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.SubjectAlternativeName(san_list), critical=False)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                key_encipherment=True,
                content_commitment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(key.public_key()),
            critical=False,
        )
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )
    _write_private_key(CERT_DIR / "server.key", key)
    _write_public_cert(CERT_DIR / "server.crt", cert)
    return cert


def _read_env():
    if not ENV_PATH.exists():
        return [], {}
    lines = ENV_PATH.read_text(encoding="utf-8").splitlines()
    values = {}
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        values[key.strip()] = value.strip()
    return lines, values


def _update_env(updates):
    lines, _ = _read_env()
    output = []
    seen = set()
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in updates:
                output.append(f"{key}={updates[key]}")
                seen.add(key)
                continue
        output.append(line)
    if output and output[-1].strip():
        output.append("")
    for key, value in updates.items():
        if key not in seen:
            output.append(f"{key}={value}")
    ENV_PATH.write_text("\n".join(output) + "\n", encoding="utf-8")


def _parse_lan_ips(values):
    lan_ips = []
    for value in values:
        for item in value.split(","):
            ip = item.strip()
            if not ip:
                continue
            parsed = ipaddress.ip_address(ip)
            if parsed.version != 4:
                raise ValueError(f"Only IPv4 LAN addresses are supported here: {ip}")
            lan_ips.append(str(parsed))
    return list(dict.fromkeys(lan_ips))


def main():
    global CERT_DIR
    parser = argparse.ArgumentParser(
        description="Generate local CA/server certificates for LAN HTTPS."
    )
    parser.add_argument(
        "--lan-ip",
        action="append",
        default=[],
        help="LAN IPv4 address to include in SAN. Repeat or comma-separate.",
    )
    parser.add_argument("--hostname", default=socket.gethostname())
    parser.add_argument("--server-name", default="student-grade.local")
    parser.add_argument("--port", type=int, default=8443)
    parser.add_argument("--https-host", default="0.0.0.0")
    parser.add_argument("--rotate-ca", action="store_true")
    parser.add_argument("--output-dir")
    parser.add_argument("--no-env-update", action="store_true")
    args = parser.parse_args()

    if args.output_dir:
        CERT_DIR = Path(args.output_dir).expanduser().resolve()

    lan_ips = _parse_lan_ips(args.lan_ip)
    CERT_DIR.mkdir(parents=True, exist_ok=True)

    ca_key, ca_cert = _load_or_create_ca(args.rotate_ca)
    san_list = _create_san_list(args.server_name, args.hostname, lan_ips)
    server_cert = _create_server_certificate(ca_key, ca_cert, args.hostname, san_list)

    if not args.no_env_update:
        _, current = _read_env()
        secret = current.get("SECRET_KEY", "")
        if secret in WEAK_SECRETS or len(secret) < 32:
            secret = secrets.token_urlsafe(48)
        trusted_hosts = [args.server_name, args.hostname, "localhost", "127.0.0.1"]
        trusted_hosts.extend(lan_ips)
        trusted_hosts = list(dict.fromkeys(trusted_hosts))

        _update_env(
            {
                "SECRET_KEY": secret,
                "SERVER_NAME": args.server_name,
                "PUBLIC_BASE_URL": f"https://{args.server_name}:{args.port}",
                "HTTPS_HOST": args.https_host,
                "HTTPS_PORT": str(args.port),
                "HTTPS_CERT_FILE": "certs/server.crt",
                "HTTPS_KEY_FILE": "certs/server.key",
                "TRUSTED_HOSTS": ",".join(trusted_hosts),
                "SESSION_COOKIE_SECURE": "1",
                "ENABLE_HSTS": "1",
            }
        )

    san_ext = server_cert.extensions.get_extension_for_class(
        x509.SubjectAlternativeName
    ).value
    print(f"LAN HTTPS certificate created in: {CERT_DIR}")
    print(f"Primary URL: https://{args.server_name}:{args.port}")
    for lan_ip in lan_ips:
        print(f"LAN IP URL: https://{lan_ip}:{args.port}")
    print(f"Certificate SAN: {', '.join(str(item) for item in san_ext)}")
    print(f"Install this CA certificate on clients: {CERT_DIR / 'lan-ca.crt'}")
    print("Never distribute lan-ca.key or server.key.")


if __name__ == "__main__":
    main()
