import asyncio
import logging
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .services import process_task
from .logging_config import get_logger

# Get logger
logger = get_logger(__name__)

router = APIRouter()

logger.info("DNS Worker router initialized")

class TaskRequest(BaseModel):
    task_id: str
    webhook_callback_url: str
    dns_config: dict

@router.post("/add")
async def receive_task(task: TaskRequest):
    """Receive new task from API"""
    logger.info("Received new DNS task", extra={
        'task_id': task.task_id,
        'webhook_callback_url': task.webhook_callback_url,
        'dns_provider': task.dns_config.get('dns_provider', 'unknown'),
        'domain': task.dns_config.get('name', 'unknown')
    })
    
    # TODO: add authorization, the endpoint is completely open.
    logger.warning("Task endpoint has no authorization - completely open")
    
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


