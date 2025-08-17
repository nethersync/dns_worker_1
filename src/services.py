import hashlib
import os
import time
from typing import Optional, Dict
import httpx
from cloudflare import Cloudflare

from starknet_py.hash.utils import message_signature

STARKNET_PRIVATE_KEY_STR = os.environ.get("STARKNET_PRIVATE_KEY")

if not STARKNET_PRIVATE_KEY_STR:
    raise ValueError("No starknet private key.")

STARKNET_PRIVATE_KEY = int(STARKNET_PRIVATE_KEY_STR, 16)


async def process_task(task_id: str, api_endpoint: str):
    """Process DNS update task"""
    # Get task details from API
    async with httpx.AsyncClient() as client:
        # Get task details
        task_response = await client.get(f"{api_endpoint}/internal/tasks/{task_id}")
        task = task_response.json()
        
        # Get domain credentials (encrypted)
        domain_response = await client.get(
            f"{api_endpoint}/internal/domains/{task['domain_id']}",
            headers={"X-Agent-Signature": sign_request()["X-Agent-Signature"]}
        )
        domain = domain_response.json()
    
    # Decrypt credentials
    credentials = decrypt_credentials(domain['api_credentials'])
    
    # Update DNS based on provider
    if domain['dns_provider'] == 'cloudflare':
        await update_cloudflare(
            credentials,
            task['subdomain'], # TODO: incorrect task key
            task['dns_records']
        )
    elif domain['dns_provider'] == 'route53':
        await update_route53(
            credentials,
            task['subdomain'],
            task['dns_records']
        )
    
    # Mark task complete
    await client.post(
        f"{api_endpoint}/api/v1/agents/tasks/{task_id}/complete",
        json={
            "proof": {"verified": True},
            "agent_signature": sign_request()
        }
    )

async def update_cloudflare(creds, subdomain, records):
    """Update Cloudflare DNS"""
    cf = Cloudflare(api_token=creds['api_token'])
    zone_id = creds['zone_id']
    
    for record in records:
        cf.dns.records.create(
            zone_id=zone_id,
            name=subdomain,
            type=record['type'],
            content=record['value'],
            ttl=record.get('ttl', 300)
        )


async def update_route53(creds, subdomain, records):
    """Update Route53 DNS"""
    cf = Cloudflare(api_token=creds['api_token'])
    zone_id = creds['zone_id']
    
    for record in records:
        cf.dns.records.create(
            zone_id=zone_id,
            name=subdomain,
            type=record['type'],
            content=record['value'],
            ttl=record.get('ttl', 300)
        )

async def register_on_chain():
    """Register agent on Starknet"""
    # Call contract to register
    pass

def decrypt_credentials(cipher: str):
    return ''

def sign_request(method: str = "GET", path: str = "", body: str = "", timestamp: Optional[int] = None) -> Dict[str, str]:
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
        # "X-Agent-Address": address, # TODO: verify that i don't need this
        "X-Agent-Timestamp": str(timestamp),
        "X-Agent-Signature": signature,
        # "X-Agent-Public-Key": str(self.public_key) # TODO: verify that i don't need this
    }

def _hash_message(message: str) -> int:
    """Hash message using Pedersen hash (Starknet compatible)"""
    message_bytes = message.encode('utf-8')    
    sha_hash = hashlib.sha256(message_bytes).digest()    
    message_hash = int.from_bytes(sha_hash[:31], 'big')  # Use 31 bytes to stay within felt bounds
    return message_hash