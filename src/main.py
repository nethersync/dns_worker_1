from fastapi import FastAPI
import httpx
from .router import router

# TODO: 
"""
    1. Receive tasks and place them in queue
    2. Transform your record data into the hosting provider's specific format
    3. Handle retry logic for failed updates
    4. Manage batch operations for efficiency
    5. Track propagation status
    6. CLI register tool to register on Worker Contract on Starknet
"""

middleware = []

app = FastAPI(
    version="0.1.0",
    middleware=middleware
)

app.include_router(router, prefix="/worker/")

# Health check endpoint
@app.get("/health", include_in_schema=False)
async def health():
    return {"status": "healthy"}