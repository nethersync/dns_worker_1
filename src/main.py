import logging
from fastapi import FastAPI
import httpx
from .router import router
from .logging_config import get_logger

# Get logger
logger = get_logger(__name__)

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

logger.info("DNS Worker application starting up")

app = FastAPI(
    version="0.1.0",
    middleware=middleware
)

logger.info("DNS Worker FastAPI application initialized", extra={
    'version': '0.1.0',
    'middleware_count': len(middleware)
})

app.include_router(router, prefix="/worker")
logger.info("Router included with prefix: /worker")

# Health check endpoint
@app.get("/health", include_in_schema=False)
async def health():
    """Health check endpoint"""
    logger.debug("Health check endpoint called")
    
    health_status = {"status": "healthy"}
    logger.debug("Health check completed successfully")
    
    return health_status