import hashlib
import json
import os
import time
from typing import Optional, Dict
import httpx
from cloudflare import Cloudflare
from pydantic import BaseModel

from starknet_py.hash.utils import message_signature, private_to_stark_key
from dotenv import load_dotenv 

load_dotenv()


class APICredentials(BaseModel):
    """Pydantic model for Cloudflare API credentials"""
    api_token: str


class DNSPayload(BaseModel):
    """Pydantic model for DNS update payload"""
    name: str  
    dns_provider: str 
    content: str 
    subdomain: str  
    record_type: str      
    ttl: int  
    comment: str  


STARKNET_PRIVATE_KEY_STR = os.getenv("STARKNET_PRIVATE_KEY")
STARKNET_ADDRESS = os.getenv("STARKNET_ADDRESS")
HUB_API_URL = os.getenv("HUB_API_URL")
HUB_API_TIMEOUT = os.getenv("HUB_API_TIMEOUT", 10) # Default to 10 seconds

if not STARKNET_PRIVATE_KEY_STR:
    raise ValueError("No starknet private key.")

if not STARKNET_ADDRESS:
    raise ValueError("No corresponding starknet address.")

if not HUB_API_URL:
    raise ValueError("Hub API URL hasn't been defined.")

STARKNET_PRIVATE_KEY = int(STARKNET_PRIVATE_KEY_STR, 16)


async def process_task(task_id: str, callback_webhook: str, payload: dict):
    """Process DNS update task"""
    async with httpx.AsyncClient(timeout=float(HUB_API_TIMEOUT)) as client:
        try:
            print(f"Processing task {task_id} for DNS provider: {payload.get('dns_provider', 'unknown')}")
            
            # Get domain credentials (encrypted)
            credentials_url = f"{HUB_API_URL}/workers/internal/tasks/cred/{task_id}"
            _response = await client.get(
                credentials_url,
                headers=sign_request(method='GET', path=credentials_url)
            )
            
            if _response.status_code != 200:
                raise Exception(f"Failed to retrieve credentials: HTTP {_response.status_code}")
                
            credentials = _response.json()
            
            # Update DNS based on provider
            if payload['dns_provider'] == 'cloudflare':
                await update_cloudflare(credentials, payload)
            elif payload['dns_provider'] == 'route53':
                await update_route53(credentials, payload)
            else:
                raise ValueError(f"Unsupported DNS provider: {payload.get('dns_provider', 'unknown')}")

            # Task completed successfully
            request_body = {
                "proof": {
                    "verified": True,
                    "status": "completed",
                    "message": f"DNS record successfully updated for {payload.get('name', 'unknown domain')}"
                }
            }
            
            print(f"Task {task_id} completed successfully")

        except Exception as e:
            # Task failed - prepare error response
            error_message = str(e)
            print(f"Task {task_id} failed with error: {error_message}")
            
            # Determine error type for better categorization
            error_type = "unknown_error"
            if "authorization" in error_message.lower() or "authentication" in error_message.lower():
                error_type = "authentication_error"
            elif "zone" in error_message.lower() or "domain" in error_message.lower():
                error_type = "domain_error"
            elif "Invalid request headers" in error_message:
                error_type = "api_configuration_error"
            elif "timeout" in error_message.lower():
                error_type = "timeout_error"
            elif "network" in error_message.lower() or "connection" in error_message.lower():
                error_type = "network_error"
            
            request_body = {
                "proof": {
                    "verified": False,
                    "status": "failed",
                    "error_type": error_type,
                    "error_message": error_message,
                    "task_id": task_id
                }
            }

        # Send callback to hub API with result (success or failure)
        try:
            # Serialize JSON with consistent ordering for signature
            json_body = json.dumps(request_body, sort_keys=True, separators=(',', ':'))
            auth_headers = sign_request(method='POST', path=callback_webhook, body=json_body)
            
            # Use the same JSON string for both signature and transmission
            auth_headers['Content-Type'] = 'application/json'
            
            callback_response = await client.post(
                f"{callback_webhook}?task_id={task_id}",
                headers=auth_headers,
                content=json_body.encode('utf-8')
            )
            
            if callback_response.status_code != 200:
                print(f"Warning: Callback to hub API failed with status {callback_response.status_code}")
            else:
                print(f"Successfully sent callback for task {task_id}")
                
        except Exception as callback_error:
            print(f"Critical error: Failed to send callback for task {task_id}: {str(callback_error)}")
            # This is a critical error - we can't report back to the hub
            raise

async def update_cloudflare(creds, payload):
    """Update Cloudflare DNS - creates or updates DNS records"""
    try:
        # Validate input data using Pydantic models
        credentials = APICredentials(**creds)
        dns_payload = DNSPayload(**payload)
        
        # Initialize Cloudflare client
        cf = Cloudflare(api_token=credentials.api_token)
        
        # Get zone ID for the domain
        zone_id = await get_zone_id(cf, dns_payload.name)
        if not zone_id:
            raise ValueError(f"Could not find zone for domain: {dns_payload.name}")
        
        # Create full DNS record name (subdomain.domain)
        record_name = f"{dns_payload.subdomain}.{dns_payload.name}"
        
        # Check if record already exists
        existing_record = await find_existing_record(
            cf, zone_id, record_name, dns_payload.record_type
        )
        
        record_data = {
            "zone_id": zone_id,
            "name": record_name,
            "type": dns_payload.record_type,
            "content": dns_payload.content,
            "ttl": dns_payload.ttl,
            "comment": dns_payload.comment
        }
        
        if existing_record:
            # Update existing record
            print(f"Updating existing {dns_payload.record_type} record for {record_name}")
            cf.dns.records.edit(
                dns_record_id=existing_record['id'],
                **record_data
            )
            print(f"Successfully updated DNS record: {record_name} -> {dns_payload.content}")
        else:
            # Create new record
            print(f"Creating new {dns_payload.record_type} record for {record_name}")
            cf.dns.records.create(**record_data)
            print(f"Successfully created DNS record: {record_name} -> {dns_payload.content}")
            
    except Exception as e:
        print(f"Error updating Cloudflare DNS: {str(e)}")
        raise


async def get_zone_id(cf: Cloudflare, domain: str) -> Optional[str]:
    """Get the zone ID for a given domain"""
    try:
        # List zones and find the one matching our domain
        zones = cf.zones.list(name=domain)
        
        for zone in zones.result:
            if zone.name == domain:
                return zone.id
                
        # If exact match not found, try finding by checking if domain is a subdomain
        # of any existing zone
        all_zones = cf.zones.list()
        for zone in all_zones.result:
            if domain.endswith(zone.name):
                return zone.id
                
        return None
    except Exception as e:
        print(f"Error getting zone ID for domain {domain}: {str(e)}")
        raise


async def find_existing_record(cf: Cloudflare, zone_id: str, record_name: str, record_type: str) -> Optional[Dict]:
    """Find an existing DNS record by name and type"""
    try:
        # Use only zone_id for listing, then filter manually for better compatibility
        records = cf.dns.records.list(zone_id=zone_id)
        
        # Filter records manually by name and type
        matching_records = []
        for record in records.result:
            if record.name == record_name and record.type == record_type:
                matching_records.append(record)
        
        if matching_records:
            return matching_records[0].__dict__
        return None
    except Exception as e:
        print(f"Error finding existing record {record_name}: {str(e)}")
        raise
    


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
    message_bytes = message.replace(" ", "").encode('utf-8')    
    sha_hash = hashlib.sha256(message_bytes).digest()    
    message_hash = int.from_bytes(sha_hash[:31], 'big')  # Use 31 bytes to stay within felt bounds
    return message_hash