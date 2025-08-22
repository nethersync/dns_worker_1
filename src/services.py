import hashlib
import json
import logging
import os
import time
from typing import Optional, Dict, Tuple
from fastapi import Request
import httpx
from cloudflare import Cloudflare
from pydantic import BaseModel

from starknet_py.hash.utils import message_signature, private_to_stark_key, verify_message_signature
from dotenv import load_dotenv 

load_dotenv()

# Configure logging
from .logging_config import configure_from_environment, get_logger

# Set up logging configuration
configure_from_environment()
logger = get_logger(__name__)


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
    logger.info(f"Starting task processing", extra={
        'task_id': task_id, 
        'callback_webhook': callback_webhook, 
        'dns_provider': payload.get('dns_provider', 'unknown')
    })
    
    async with httpx.AsyncClient(timeout=float(HUB_API_TIMEOUT)) as client:
        try:
            logger.info(f"Processing task {task_id} for DNS provider: {payload.get('dns_provider', 'unknown')}")
            
            # Get domain credentials (encrypted)
            credentials_url = f"{HUB_API_URL}/workers/internal/tasks/cred/{task_id}"
            _response = await client.get(
                credentials_url,
                headers=sign_request(method='GET', path=credentials_url)
            )
            
            if _response.status_code != 200:
                logger.error(f"Failed to retrieve credentials for task {task_id}", extra={
                    'status_code': _response.status_code,
                    'response_text': _response.text
                })
                raise Exception(f"Failed to retrieve credentials: HTTP {_response.status_code}")
                
            credentials = _response.json()
            logger.debug(f"Successfully retrieved credentials for task {task_id}")
            
            # Update DNS based on provider
            logger.info(f"Updating DNS for provider: {payload['dns_provider']}", extra={'task_id': task_id})
            if payload['dns_provider'] == 'cloudflare':
                await update_cloudflare(credentials, payload)
            elif payload['dns_provider'] == 'route53':
                await update_route53(credentials, payload)
            else:
                error_msg = f"Unsupported DNS provider: {payload.get('dns_provider', 'unknown')}"
                logger.error(error_msg, extra={'task_id': task_id})
                raise ValueError(error_msg)

            # Task completed successfully
            request_body = {
                "proof": {
                    "verified": True,
                    "status": "completed",
                    "message": f"DNS record successfully updated for {payload.get('name', 'unknown domain')}"
                }
            }
            
            logger.info(f"Task {task_id} completed successfully", extra={
                'task_id': task_id,
                'dns_provider': payload.get('dns_provider'),
                'domain': payload.get('name')
            })

        except Exception as e:
            # Task failed - prepare error response
            error_message = str(e)
            logger.error(f"Task {task_id} failed with error: {error_message}", extra={
                'task_id': task_id,
                'error_type': type(e).__name__,
                'error_message': error_message
            }, exc_info=True)
            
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
            
            auth_headers['Content-Type'] = 'application/json'
            
            callback_response = await client.post(
                f"{callback_webhook}?task_id={task_id}",
                headers=auth_headers,
                content=json_body.encode('utf-8')
            )
            
            if callback_response.status_code != 200:
                logger.warning(f"Callback to hub API failed", extra={
                    'task_id': task_id,
                    'status_code': callback_response.status_code,
                    'response_text': callback_response.text
                })
            else:
                logger.info(f"Successfully sent callback for task {task_id}", extra={'task_id': task_id})
                
        except Exception as callback_error:
            logger.critical(f"Critical error: Failed to send callback for task {task_id}: {str(callback_error)}", extra={
                'task_id': task_id,
                'callback_error': str(callback_error)
            }, exc_info=True)
            # This is a critical error - we can't report back to the hub
            raise

async def update_cloudflare(creds, payload):
    """Update Cloudflare DNS - creates or updates DNS records"""
    logger.info("Starting Cloudflare DNS update", extra={
        'domain': payload.get('name'),
        'subdomain': payload.get('subdomain'),
        'record_type': payload.get('record_type'),
        'content': payload.get('content')
    })
    
    try:
        # Validate input data using Pydantic models
        logger.debug("Validating credentials and payload")
        credentials = APICredentials(**creds)
        dns_payload = DNSPayload(**payload)
        logger.debug("Credentials and payload validation successful")
        
        # Initialize Cloudflare client
        logger.debug("Initializing Cloudflare client")
        cf = Cloudflare(api_token=credentials.api_token)
        logger.debug("Cloudflare client initialized successfully")
        
        # Get zone ID for the domain
        logger.debug(f"Getting zone ID for domain: {dns_payload.name}")
        zone_id = await get_zone_id(cf, dns_payload.name)
        if not zone_id:
            error_msg = f"Could not find zone for domain: {dns_payload.name}"
            logger.error(error_msg)
            raise ValueError(error_msg)
        logger.debug(f"Found zone ID: {zone_id} for domain: {dns_payload.name}")
        
        # Create full DNS record name (subdomain.domain)
        record_name = f"{dns_payload.subdomain}.{dns_payload.name}"
        logger.debug(f"Full record name: {record_name}")
        
        # Check if record already exists
        logger.debug(f"Checking for existing {dns_payload.record_type} record: {record_name}")
        existing_record = await find_existing_record(
            cf, zone_id, record_name, dns_payload.record_type
        )
        if existing_record:
            logger.debug(f"Found existing record with ID: {existing_record.get('id')}")
        else:
            logger.debug("No existing record found")
        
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
            logger.info(f"Updating existing {dns_payload.record_type} record for {record_name}", extra={
                'record_id': existing_record['id'],
                'record_name': record_name,
                'record_type': dns_payload.record_type,
                'new_content': dns_payload.content
            })
            cf.dns.records.edit(
                dns_record_id=existing_record['id'],
                **record_data
            )
            logger.info(f"Successfully updated DNS record: {record_name} -> {dns_payload.content}")
        else:
            # Create new record
            logger.info(f"Creating new {dns_payload.record_type} record for {record_name}", extra={
                'record_name': record_name,
                'record_type': dns_payload.record_type,
                'content': dns_payload.content,
                'ttl': dns_payload.ttl
            })
            cf.dns.records.create(**record_data)
            logger.info(f"Successfully created DNS record: {record_name} -> {dns_payload.content}")
            
    except Exception as e:
        logger.error(f"Error updating Cloudflare DNS: {str(e)}", extra={
            'domain': payload.get('name'),
            'subdomain': payload.get('subdomain'),
            'record_type': payload.get('record_type'),
            'error_type': type(e).__name__
        }, exc_info=True)
        raise


async def get_zone_id(cf: Cloudflare, domain: str) -> Optional[str]:
    """Get the zone ID for a given domain"""
    logger.debug(f"Getting zone ID for domain: {domain}")
    
    try:
        # List zones and find the one matching our domain
        logger.debug(f"Listing zones for exact match: {domain}")
        zones = cf.zones.list(name=domain)
        
        for zone in zones.result:
            if zone.name == domain:
                logger.debug(f"Found exact zone match: {zone.name} with ID: {zone.id}")
                return zone.id
                
        # If exact match not found, try finding by checking if domain is a subdomain
        # of any existing zone
        logger.debug(f"No exact match found, searching for parent zones for domain: {domain}")
        all_zones = cf.zones.list()
        for zone in all_zones.result:
            if domain.endswith(zone.name):
                logger.debug(f"Found parent zone match: {zone.name} with ID: {zone.id} for domain: {domain}")
                return zone.id
                
        logger.warning(f"No zone found for domain: {domain}")
        return None
    except Exception as e:
        logger.error(f"Error getting zone ID for domain {domain}: {str(e)}", extra={
            'domain': domain,
            'error_type': type(e).__name__
        }, exc_info=True)
        raise


async def find_existing_record(cf: Cloudflare, zone_id: str, record_name: str, record_type: str) -> Optional[Dict]:
    """Find an existing DNS record by name and type"""
    logger.debug(f"Searching for existing {record_type} record: {record_name} in zone: {zone_id}")
    
    try:
        # Use only zone_id for listing, then filter manually for better compatibility
        logger.debug(f"Listing all DNS records for zone: {zone_id}")
        records = cf.dns.records.list(zone_id=zone_id)
        
        # Filter records manually by name and type
        matching_records = []
        records_found = len(records.result) if records.result else 0
        logger.debug(f"Found {records_found} total records in zone, filtering for {record_type} records named {record_name}")
        
        for record in records.result:
            if record.name == record_name and record.type == record_type:
                logger.debug(f"Found matching record: ID={record.id}, name={record.name}, type={record.type}")
                matching_records.append(record)
        
        if matching_records:
            logger.debug(f"Returning first of {len(matching_records)} matching records")
            return matching_records[0].__dict__
        
        logger.debug(f"No existing {record_type} record found for {record_name}")
        return None
    except Exception as e:
        logger.error(f"Error finding existing record {record_name}: {str(e)}", extra={
            'zone_id': zone_id,
            'record_name': record_name,
            'record_type': record_type,
            'error_type': type(e).__name__
        }, exc_info=True)
        raise
    


async def update_route53(creds, payload):
    """Update Route53 DNS"""
    logger.warning("Route53 DNS update called but not implemented yet", extra={
        'domain': payload.get('name'),
        'subdomain': payload.get('subdomain'),
        'record_type': payload.get('record_type')
    })
    # TODO: Implement Route53 DNS update
    raise NotImplementedError("Route53 DNS update not implemented yet")


async def update_namecheap(creds, payload):
    """Update namecheap DNS"""
    logger.warning("namecheap DNS update called but not implemented yet", extra={
        'domain': payload.get('name'),
        'subdomain': payload.get('subdomain'),
        'record_type': payload.get('record_type')
    })
    # TODO: Implement namecheap DNS update
    raise NotImplementedError("namecheap DNS update not implemented yet")

async def register_on_chain():
    """Register agent on Starknet"""
    logger.warning("On-chain registration called but not implemented yet")
    # TODO: Implement Starknet contract registration
    raise NotImplementedError("On-chain registration not implemented yet")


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
    logger.debug(f"Creating signature for {method} request to {path}")
    
    if timestamp is None:
        timestamp = int(time.time())
    
    logger.debug(f"Using timestamp: {timestamp}")
    
    # Create message to sign
    message_parts = [
        method.upper(),
        path,
        str(timestamp),
        body if body else ""
    ]
    message = "|".join(message_parts)
    logger.debug(f"Message to sign: {message[:100]}..." if len(message) > 100 else f"Message to sign: {message}")
    
    message_hash = _hash_message(message)
    logger.debug(f"Message hash: {message_hash}")
    
    # Sign with Starknet private key
    logger.debug("Signing message with Starknet private key")
    r, s = message_signature(msg_hash=message_hash, priv_key=STARKNET_PRIVATE_KEY)
    logger.debug(f"Signature components - r: {r}, s: {s}")

    # generate worker Starknet address from private key
    starknet_public_key = private_to_stark_key(STARKNET_PRIVATE_KEY)
    logger.debug(f"Generated public key: {starknet_public_key}")
    
    # Combine r and s into single signature string (hex format)
    signature = f"{r:064x}{s:064x}"  # 64 hex chars each for r and s
    logger.debug(f"Final signature length: {len(signature)} characters")
    
    headers = {
        "X-Worker-Address": str(STARKNET_ADDRESS), 
        "X-Worker-Timestamp": str(timestamp),
        "X-Worker-Signature": signature,
        "X-Worker-Public-Key": str(starknet_public_key)
    }
    
    logger.debug(f"Generated authentication headers for {method} {path}")
    return headers



class SignatureVerificationError(Exception):
    pass


async def verify_hub_auth(request: Request) -> Tuple[str, Dict]:
    """
    Verify worker signature and return worker address and metadata
    
    Returns:
        Tuple of (worker_address, verification_metadata)
    """
    # Extract signature headers
    hub_address = request.headers.get("X-Hub-Address")
    timestamp_str = request.headers.get("X-Hub-Timestamp")
    signature = request.headers.get("X-Hub-Signature")
    public_key_str = request.headers.get("X-Hub-Public-Key")
    
    if not all([hub_address, timestamp_str, signature, public_key_str]):
        raise SignatureVerificationError("Missing required signature headers")
    
    # At this point, we know all values are not None due to the check above
    assert hub_address is not None
    assert timestamp_str is not None
    assert signature is not None
    assert public_key_str is not None
    
    try:
        timestamp = int(timestamp_str)
        public_key = int(public_key_str)
        
        # Extract r and s from combined signature (128 hex chars total)
        if len(signature) != 128:
            raise ValueError("Invalid signature length")
            
        # Convert hex signature to list of integers for verify_message_signature
        # Split into r and s components (64 chars each)
        r_hex = signature[:64]
        s_hex = signature[64:]
        signature_list = [int(r_hex, 16), int(s_hex, 16)]
            
    except ValueError as e:
        print('error', e)
        raise SignatureVerificationError("Invalid signature header format")
            
    # Reconstruct message that was signed
    method = request.method
    path = str(request.base_url).rstrip("/") + request.url.path
    
    # Get request body
    body = ""
    if method in ["POST", "PUT", "PATCH"]:
        body_bytes = await request.body()
        if body_bytes:
            try:
                # Attempt to parse as JSON and canonicalize
                json_body = json.loads(body_bytes.decode('utf-8'))
                body = json.dumps(json_body, sort_keys=True, separators=(',', ':'))
            except json.JSONDecodeError:
                # If not JSON, use the raw body string
                body = body_bytes.decode('utf-8')
    
    message_parts = [
        method.upper(),
        path,
        str(timestamp),
        body
    ]
    message = "|".join(message_parts)
    message_hash = _hash_message(message)
    
    try:
        is_valid = verify_message_signature(msg_hash=message_hash, signature=signature_list, public_key=public_key)
    except Exception as e:
        logger.error(f"Signature verification failed for hub {hub_address}: {str(e)}")
        raise SignatureVerificationError(f"Signature verification failed: {str(e)}")
    
    if not is_valid:
        logger.warning(f"Invalid signature for hub {hub_address}")
        raise SignatureVerificationError("Invalid signature")
    
    current_time = int(time.time())
    logger.info(f"Successfully verified hub signature for {hub_address}")
    
    # Return agent info and metadata
    return hub_address, {
        "verified_at": current_time,
        "public_key": public_key,
        "signature": signature
    }



def _hash_message(message: str) -> int:
    """Hash message using Pedersen hash (Starknet compatible)"""
    logger.debug(f"Hashing message of length: {len(message)}")
    
    message_bytes = message.replace(" ", "").encode('utf-8')    
    logger.debug(f"Message bytes length: {len(message_bytes)}")
    
    sha_hash = hashlib.sha256(message_bytes).digest()    
    message_hash = int.from_bytes(sha_hash[:31], 'big')  # Use 31 bytes to stay within felt bounds
    
    logger.debug(f"Generated message hash: {message_hash}")
    return message_hash