import asyncio
import hashlib
import logging
import os
import time
from typing import Dict, Tuple
from fastapi import APIRouter, HTTPException, Header, Request, Depends
from pydantic import BaseModel
from starknet_py.hash.utils import verify_message_signature

from .services import process_task, verify_hub_auth
from .logging_config import get_logger

# Get logger
logger = get_logger(__name__)

router = APIRouter()

logger.info("DNS Worker router initialized")

# Load hub authorization configuration
AUTHORIZED_HUB_ADDRESS = os.getenv("AUTHORIZED_HUB_ADDRESS")
if not AUTHORIZED_HUB_ADDRESS:
    raise ValueError("AUTHORIZED_HUB_ADDRESS environment variable not set")

# Optional: Add multiple authorized hub addresses (comma-separated)
AUTHORIZED_HUB_ADDRESSES = set([addr.strip() for addr in AUTHORIZED_HUB_ADDRESS.split(",") if addr.strip()])

logger.info(f"Authorized hub addresses: {AUTHORIZED_HUB_ADDRESSES}")

class TaskRequest(BaseModel):
    task_id: str
    webhook_callback_url: str
    dns_config: dict

# async def verify_hub_signature(
#     request: Request,

#     # x_hub_address: str = Header(..., description="Hub Starknet address"),
#     # x_hub_timestamp: str = Header(..., description="Request timestamp"), 
#     # x_hub_signature: str = Header(..., description="Request signature"),
#     # x_hub_public_key: str = Header(..., description="Hub Starknet public key")
# ) -> Dict[str, str]:
#     """
#     Verify that the request comes from an authorized hub with valid Starknet signature
    
#     Returns the verified hub information for logging
#     """
#     hub_address, verification_metadata = await verify_worker_auth(request)
    
#     try:
#         # 1. Verify hub address is authorized
#         if x_hub_address not in AUTHORIZED_HUB_ADDRESSES:
#             logger.warning(f"Unauthorized hub address attempted access: {x_hub_address}")
#             raise HTTPException(
#                 status_code=403, 
#                 detail=f"Hub address {x_hub_address} not authorized"
#             )
        
#         # 2. Verify timestamp (prevent replay attacks)
#         try:
#             request_timestamp = int(x_hub_timestamp)
#             current_timestamp = int(time.time())
#             time_diff = abs(current_timestamp - request_timestamp)
            
#             # Allow 5 minute window for clock skew
#             if time_diff > 300:
#                 logger.warning(f"Request timestamp too old or too far in future", extra={
#                     'request_timestamp': request_timestamp,
#                     'current_timestamp': current_timestamp,
#                     'time_diff_seconds': time_diff
#                 })
#                 raise HTTPException(
#                     status_code=401, 
#                     detail="Request timestamp invalid or expired"
#                 )
                
#         except ValueError:
#             logger.error(f"Invalid timestamp format: {x_hub_timestamp}")
#             raise HTTPException(status_code=400, detail="Invalid timestamp format")
        
#         # 3. Get request body for signature verification
#         body = await request.body()
#         body_str = body.decode('utf-8') if body else ""
        
#         # 4. Recreate the message that should have been signed
#         message_parts = [
#             request.method.upper(),
#             str(request.url.path),
#             x_hub_timestamp,
#             body_str
#         ]
#         message = "|".join(message_parts)
#         logger.debug(f"Reconstructed message for verification: {message[:100]}...")
        
#         # 5. Hash the message using the same method as signing
#         message_hash = _hash_message(message)
#         logger.debug(f"Message hash for verification: {message_hash}")
        
#         # 6. Parse signature components (r and s)
#         if len(x_hub_signature) != 128:  # 64 hex chars each for r and s
#             logger.error(f"Invalid signature length: {len(x_hub_signature)}, expected 128")
#             raise HTTPException(status_code=400, detail="Invalid signature format")
        
#         try:
#             r = int(x_hub_signature[:64], 16)
#             s = int(x_hub_signature[64:], 16)
#             public_key = int(x_hub_public_key)
#         except ValueError as e:
#             logger.error(f"Error parsing signature or public key: {str(e)}")
#             raise HTTPException(status_code=400, detail="Invalid signature or public key format")
        
#         # 7. Verify the signature using Starknet cryptography
#         logger.debug("Verifying Starknet signature")
#         is_valid = verify_message_signature(
#             msg_hash=message_hash,
#             signature=[r, s],
#             public_key=public_key
#         )
        
#         if not is_valid:
#             logger.warning(f"Invalid signature from hub {x_hub_address}")
#             raise HTTPException(status_code=401, detail="Invalid signature")
        
#         logger.info(f"Successfully verified signature from authorized hub", extra={
#             'hub_address': x_hub_address,
#             'public_key': x_hub_public_key,
#             'timestamp': x_hub_timestamp
#         })
        
#         return {
#             "hub_address": x_hub_address,
#             "public_key": x_hub_public_key,
#             "timestamp": x_hub_timestamp
#         }
        
#     except HTTPException:
#         # Re-raise HTTP exceptions as-is
#         raise
#     except Exception as e:
#         logger.error(f"Unexpected error during signature verification: {str(e)}", extra={
#             'hub_address': x_hub_address,
#             'error_type': type(e).__name__
#         }, exc_info=True)
#         raise HTTPException(status_code=500, detail="Signature verification failed")

@router.post("/add")
async def receive_task(
    request: Request
):
    """Receive new task from authorized hub API"""
    hub_address, verification_metadata = await verify_hub_auth(request)

    try:
        body = await request.json()
        task = TaskRequest(**body)
    except Exception as e:
        logger.error(f"Failed to parse request body: {str(e)}", exc_info=True)
        raise HTTPException(status_code=400, detail="Invalid request body")

    logger.info("Received new DNS task from verified hub", extra={
        'task_id': task.task_id,
        'webhook_callback_url': task.webhook_callback_url,
        'dns_provider': task.dns_config.get('dns_provider', 'unknown'),
        'domain': task.dns_config.get('name', 'unknown'),
        'hub_address': hub_address
    })
    
    try:
        logger.debug(f"Creating async task for task_id: {task.task_id}")
        asyncio.create_task(process_task(task.task_id, task.webhook_callback_url, task.dns_config))
        
        logger.info(f"Task {task.task_id} accepted and queued for processing")
        return {"status": "accepted"}
    except Exception as e:
        logger.error(f"Failed to accept task {task.task_id}: {str(e)}", extra={
            'task_id': task.task_id,
            'error_type': type(e).__name__
        }, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to process task: {str(e)}")


