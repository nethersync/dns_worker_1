from fastapi import APIRouter

router = APIRouter()

@router.post("/")
async def handle_dns_task(value):
    print(value, "message received")
    return {"message": "Message received!"}


