import hashlib
import json
import logging
import os
import time
from typing import Optional, Dict, Tuple
from fastapi import Request
import httpx
from pydantic import BaseModel

from starknet_py.hash.utils import message_signature, private_to_stark_key, verify_message_signature
from dotenv import load_dotenv

from .providers.cloudflare import update_cloudflare 

load_dotenv()

# Configure logging
from .logging_config import configure_from_environment, get_logger

# Set up logging configuration
configure_from_environment()
logger = get_logger(__name__)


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