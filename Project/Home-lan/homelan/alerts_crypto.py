"""Отдельная инфраструктура сертификатов и ключ шифрования уведомлений для каждого шунта."""
import base64
from datetime import datetime,timedelta,timezone
import ipaddress
import os
from cryptography import x509
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.x509.oid import NameOID,ExtendedKeyUsageOID

def provision(host):
    now=datetime.now(timezone.utc)
    key=ec.generate_private_key(ec.SECP256R1())
    name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'HomeLAN Alerts private CA')])
    def builder(subject,public,issuer):
        return (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer).public_key(public)
                .serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(minutes=5)))
    ca=(builder(name,key.public_key(),name).not_valid_after(now+timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=True,path_length=0),critical=True)
        .add_extension(x509.KeyUsage(False,False,False,False,False,True,True,False,False),critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()),False).sign(key,hashes.SHA256()))
    def pem_key(k):return k.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()).decode()
    result={'ca':ca.public_bytes(serialization.Encoding.PEM).decode(),'ca_key':pem_key(key),
            'encryption_key':base64.urlsafe_b64encode(os.urandom(32)).decode()}
    for role in ('server','ingest','reader','manage'):
        child=ec.generate_private_key(ec.SECP256R1())
        subject=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'HomeLAN Alerts '+role)])
        cert=(builder(subject,child.public_key(),name).not_valid_after(now+timedelta(days=365))
              .add_extension(x509.BasicConstraints(ca=False,path_length=None),True)
              .add_extension(x509.KeyUsage(True,False,False,False,False,False,False,False,False),True)
              .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH if role=='server' else ExtendedKeyUsageOID.CLIENT_AUTH]),False)
              .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(key.public_key()),False)
              .add_extension(x509.SubjectKeyIdentifier.from_public_key(child.public_key()),False))
        if role=='server':
            try:san=x509.IPAddress(ipaddress.ip_address(host))
            except ValueError:san=x509.DNSName(host)
            cert=cert.add_extension(x509.SubjectAlternativeName([san]),False)
        cert=cert.sign(key,hashes.SHA256())
        result[role+'_cert']=cert.public_bytes(serialization.Encoding.PEM).decode()
        result[role+'_key']=pem_key(child)
    return result

def fingerprint(cert):
    return x509.load_pem_x509_certificate(cert.encode()).fingerprint(hashes.SHA256()).hex()

def sealed(key,data):
    nonce=os.urandom(12)
    encrypted=ChaCha20Poly1305(base64.urlsafe_b64decode(key)).encrypt(nonce,data,None)
    return base64.urlsafe_b64encode(nonce+encrypted).decode().rstrip('=')
