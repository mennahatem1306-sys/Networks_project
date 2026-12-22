"""Provision a new private lab directory outside Git for the HTTPS/MQTT gateway."""
import argparse
from datetime import datetime, timedelta, timezone
import ipaddress
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "config/security"
PEM = serialization.Encoding.PEM


def certificates(folder, address):
    now = datetime.now(timezone.utc)
    issuer = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    server = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ca_name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "MCT431 lab CA")])

    def build(subject, key, ca):
        return (x509.CertificateBuilder().subject_name(subject).issuer_name(ca_name)
                .public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=90))
                .add_extension(x509.BasicConstraints(ca=ca, path_length=0 if ca else None), True)
                .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), False)
                .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer.public_key()), False)
                .add_extension(x509.KeyUsage(
                    digital_signature=True, content_commitment=False,
                    key_encipherment=not ca, data_encipherment=False,
                    key_agreement=False, key_cert_sign=ca, crl_sign=ca,
                    encipher_only=False, decipher_only=False), True))

    ca = build(ca_name, issuer, True).sign(issuer, hashes.SHA256())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, str(address))])
    cert = (build(name, server, False)
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(address)]), False)
            .add_extension(x509.ExtendedKeyUsage([x509.ExtendedKeyUsageOID.SERVER_AUTH]), False)
            .sign(issuer, hashes.SHA256()))
    (folder / "ca.pem").write_bytes(ca.public_bytes(PEM))
    (folder / "server.pem").write_bytes(cert.public_bytes(PEM))
    (folder / "server.key").write_bytes(server.private_bytes(
        PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))


def provision(folder, host, passwd, mqtt_port=8883, wss_port=9002):
    address = ipaddress.IPv4Address(host)
    if address.is_unspecified or address.is_multicast:
        raise ValueError("Use the gateway's actual LAN or loopback IPv4 address")
    folder = Path(folder).resolve()
    if folder.is_relative_to(ROOT):
        raise ValueError("Keep credentials outside the repository")
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    if os.name == "nt":
        user = subprocess.check_output(["whoami"], text=True).strip()
        subprocess.run(["icacls", str(folder), "/inheritance:r", "/grant:r", user + ":(OI)(CI)F"],
                       check=True, stdout=subprocess.DEVNULL)
    certificates(folder, address)
    accounts = {key: secrets.token_urlsafe(24) for key in ("operator", "gateway", "benchmark", "esp32b")}
    password_file = folder / "passwords"
    password_file.write_text("".join(f"{k}:{v}\n" for k, v in accounts.items()), encoding="ascii")
    subprocess.run([str(Path(passwd).resolve()), "-U", "passwords"], cwd=folder, check=True)
    for user in ("operator", "esp32b"):
        (folder / (user + ".json")).write_text(json.dumps(dict(
            username=user, password=accounts[user], host=host, port=wss_port if user == "operator"
            else mqtt_port)), encoding="utf-8")
    settings = {"M2_BROKER": host, "M2_CA_FILE": str(folder / "ca.pem"),
                "M2_MQTT_PORT": str(mqtt_port), "MCT431_INSPECTION_HOST": host}
    for role in ("GATEWAY", "BENCHMARK"):
        settings[f"M2_{role}_USER"] = role.lower()
        settings[f"M2_{role}_PASSWORD"] = accounts[role.lower()]
    (folder / "gateway.json").write_text(json.dumps(settings), encoding="utf-8")
    config = (TEMPLATES / "mosquitto.conf.in").read_text(encoding="utf-8")
    config = config.replace("@HOST@", host).replace("@MQTT@", str(mqtt_port)).replace("@WSS@", str(wss_port))
    (folder / "mosquitto.conf").write_text(config, encoding="utf-8")
    shutil.copyfile(TEMPLATES / "acl", folder / "acl")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True)
    parser.add_argument("--directory", required=True, type=Path)
    parser.add_argument("--passwd", required=True, type=Path)
    args = parser.parse_args()
    provision(args.directory, args.host, args.passwd)
    print("Created private lab settings in", args.directory)
