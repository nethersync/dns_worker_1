import hashlib
import os
import time
from typing import Optional, Dict
import httpx
from cloudflare import Cloudflare

from starknet_py.hash.utils import message_signature, private_to_stark_key
from dotenv import load_dotenv 

load_dotenv()

STARKNET_PRIVATE_KEY_STR = os.getenv("STARKNET_PRIVATE_KEY")
STARKNET_ADDRESS = os.getenv("STARKNET_ADDRESS")
HUB_API_URL = os.getenv("HUB_API_URL")

if not STARKNET_PRIVATE_KEY_STR:
    raise ValueError("No starknet private key.")

if not STARKNET_ADDRESS:
    raise ValueError("No corresponding starknet address.")

if not HUB_API_URL:
    raise ValueError("Hub API URL hasn't been defined.")

STARKNET_PRIVATE_KEY = int(STARKNET_PRIVATE_KEY_STR, 16)


async def process_task(task_id: str, callback_webhook: str, payload: dict):
    """Process DNS update task"""
    # Get task details from API
    async with httpx.AsyncClient() as client:
        # Get domain credentials (encrypted)
        _response = await client.get(
            f"{HUB_API_URL}/workers/internal/tasks/cred/{task_id}",
            headers={"X-Worker-Signature": sign_request()["X-Worker-Signature"]}
        )
        encrypted_credentials = _response.json()
    
        # Decrypt credentials
        # credentials = decrypt_credentials(encrypted_credentials)
        credentials = encrypted_credentials
        print('credentials', credentials)
        
        # Update DNS based on provider
        if payload['dns_provider'] == 'cloudflare':
            await update_cloudflare(
                credentials,
                payload
            )
        elif payload['dns_provider'] == 'route53':
            await update_route53(
                credentials,
                payload
            )

        sign_request_result = sign_request(method='POST')

        auth_headers = {
            "X-Worker-Signature": sign_request_result["X-Worker-Signature"],
            "X-Worker-Timestamp": sign_request_result["X-Worker-Timestamp"],
            "X-Worker-Address": sign_request_result["X-Worker-Address"],
            "X-Worker-Public-Key": sign_request_result["X-Worker-Public-Key"]
        }

        print('auth_headers>>', auth_headers)
        
        # Mark task complete
        await client.post(
            f"{callback_webhook}?task_id={task_id}",
            headers=auth_headers,
            json={
                "proof": {
                    "verified": True
                    }
                }
        )

async def update_cloudflare(creds, payload):
    """Update Cloudflare DNS"""
    cf = Cloudflare(api_token=creds['api_token'])
    # TODO:
    pass


async def update_route53(creds, payload):
    """Update Route53 DNS"""
    # TODO:
    pass

async def register_on_chain():
    """Register agent on Starknet"""
    # Call contract to register
    pass

def decrypt_credentials(cipher: dict):
    # TODO:
    return cipher

def sign_request(method: str="GET", path: str="", body: str="", timestamp: Optional[int]=None) -> Dict[str, str]:
    """
    Create a signature for API requests using Starknet ECDSA
    
    Args:
        method: HTTP method (GET, POST, etc.)
        path: API path being requested
        body: Request body (empty string for GET requests)
        timestamp: Unix timestamp (auto-generated if None)
    
    Returns:
        Dictionary with signature headers
    """
    if timestamp is None:
        timestamp = int(time.time())
    
    # Create message to sign
    message_parts = [
        method.upper(),
        path,
        str(timestamp),
        body if body else ""
    ]
    message = "|".join(message_parts)
    
    # Hash the message
    message_hash = _hash_message(message)
    
    # Sign with Starknet private key
    r, s = message_signature(msg_hash=message_hash, priv_key=STARKNET_PRIVATE_KEY)

    # generate worker Starknet address from private key
    starknet_public_key = private_to_stark_key(STARKNET_PRIVATE_KEY)
    
    # Combine r and s into single signature string (hex format)
    signature = f"{r:064x}{s:064x}"  # 64 hex chars each for r and s
    
    return {
        "X-Worker-Address": str(STARKNET_ADDRESS), # TODO: verify that i don't need this
        "X-Worker-Timestamp": str(timestamp),
        "X-Worker-Signature": signature,
        "X-Worker-Public-Key": str(starknet_public_key) # TODO: verify that i don't need this
    }

def _hash_message(message: str) -> int:
    """Hash message using Pedersen hash (Starknet compatible)"""
    message_bytes = message.encode('utf-8')    
    sha_hash = hashlib.sha256(message_bytes).digest()    
    message_hash = int.from_bytes(sha_hash[:31], 'big')  # Use 31 bytes to stay within felt bounds
    return message_hash