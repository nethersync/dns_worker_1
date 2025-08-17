import asyncio
from fastapi import APIRouter
from pydantic import BaseModel

from .services import process_task

router = APIRouter()

class TaskRequest(BaseModel):
    task_id: str
    endpoint: str
    webhook_callback_url: str
    payload: dict

@router.post("/add")
async def receive_task(task: TaskRequest):
    """Receive new task from API"""
    asyncio.create_task(process_task(task.task_id, task.endpoint, task.webhook_callback_url, task.payload))
    return {"status": "accepted"}


