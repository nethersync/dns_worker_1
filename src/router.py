import asyncio
import os
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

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

AUTHORIZED_HUB_ADDRESSES = set([addr.strip() for addr in AUTHORIZED_HUB_ADDRESS.split(",") if addr.strip()])

logger.info(f"Authorized hub addresses: {AUTHORIZED_HUB_ADDRESSES}")

class TaskRequest(BaseModel):
    task_id: str
    webhook_callback_url: str
    dns_config: dict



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


