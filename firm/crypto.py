import json
from cryptography.fernet import Fernet, MultiFernet
from django.conf import settings


def cipher():
    return MultiFernet([Fernet(key.encode("ascii")) for key in settings.ENQUIRY_ENCRYPTION_KEYS])


def encrypt_details(details):
    return cipher().encrypt(json.dumps(details, ensure_ascii=False).encode("utf-8")).decode("ascii")


def decrypt_details(token):
    return json.loads(cipher().decrypt(token.encode("ascii")).decode("utf-8"))
