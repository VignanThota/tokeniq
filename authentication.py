import hashlib
import hmac
import time

def generate_signature(secret, message):
    message = bytes(message, 'utf-8')
    secret = bytes(secret, 'utf-8')
    hashcode = hmac.new(secret, message, hashlib.sha256)
    return hashcode.hexdigest()

def get_headers(api_key: str, api_secret: str,
                method: str, path: str,
                query_string: str = "", payload: str = ""):

    timestamp = str(int(time.time()))
    method = method.upper()
    signature = generate_signature(api_secret, f"{method}{timestamp}{path}{query_string}{payload}")
    return {
    'api-key': api_key,
    'timestamp': timestamp,
    'signature': signature,
    'User-Agent': 'python-rest-client',
    'Accept': 'application/json'
    }
