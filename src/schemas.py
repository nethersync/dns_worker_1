
from pydantic import BaseModel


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

