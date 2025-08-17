import hashlib
import os
import time
from typing import Optional, Dict
import httpx
from cloudflare import Cloudflare

from starknet_py.hash.utils import message_signature
from dotenv import load_dotenv 

load_dotenv()

STARKNET_PRIVATE_KEY_STR = os.getenv("STARKNET_PRIVATE_KEY")

if not STARKNET_PRIVATE_KEY_STR:
    raise ValueError("No starknet private key.")

STARKNET_PRIVATE_KEY = int(STARKNET_PRIVATE_KEY_STR, 16)


async def process_task(task_id: str, api_endpoint: str, callback_webhook: str, payload: dict):
    """Process DNS update task"""
    # Get task details from API
    async with httpx.AsyncClient() as client:
        # Get domain credentials (encrypted)
        _response = await client.get(
            f"{api_endpoint}/workers/internal/tasks/cred/{task_id}",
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
        
        # Mark task complete
        await client.post(
            f"{callback_webhook}",
            headers={"X-Worker-Signature": sign_request()["X-Worker-Signature"]},
            json={
                "proof": {
                    "verified": True
                    }
                }
        )

async def update_cloudflare(creds, payload):
    """Update Cloudflare DNS"""
    cf = Cloudflare(api_token=creds['api_token'])
    pass
    
    # for record in records:
    #     cf.dns.records.create(
    #         zone_id=zone_id,
    #         name=subdomain,
    #         type=record['type'],
    #         content=record['value'],
    #         ttl=record.get('ttl', 300)
    #     )


async def update_route53(creds, payload):
    """Update Route53 DNS"""
    pass

async def register_on_chain():
    """Register agent on Starknet"""
    # Call contract to register
    pass

def decrypt_credentials(cipher: dict):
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
    
    # Combine r and s into single signature string (hex format)
    signature = f"{r:064x}{s:064x}"  # 64 hex chars each for r and s
    
    return {
        # "X-Worker-Address": address, # TODO: verify that i don't need this
        "X-Worker-Timestamp": str(timestamp),
        "X-Worker-Signature": signature,
        # "X-Worker-Public-Key": str(self.public_key) # TODO: verify that i don't need this
    }

def _hash_message(message: str) -> int:
    """Hash message using Pedersen hash (Starknet compatible)"""
    message_bytes = message.encode('utf-8')    
    sha_hash = hashlib.sha256(message_bytes).digest()    
    message_hash = int.from_bytes(sha_hash[:31], 'big')  # Use 31 bytes to stay within felt bounds
    return message_hash