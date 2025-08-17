import asyncio
from fastapi import APIRouter

from .services import process_task

router = APIRouter()

@router.post("/add")
async def receive_task(task_id: str, webhook_callback_url: str):
    """Receive new task from API"""
    asyncio.create_task(process_task(task_id, webhook_callback_url))
    return {"status": "accepted"}


