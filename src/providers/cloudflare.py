from typing import Dict, Optional
from cloudflare import Cloudflare

from ..schemas import APICredentials, DNSPayload   

from ..logging_config import configure_from_environment, get_logger

# Set up logging configuration
configure_from_environment()
logger = get_logger(__name__)

async def update_cloudflare(creds, payload):
    """Update Cloudflare DNS - creates or updates DNS records"""
    logger.info("Starting Cloudflare DNS update", extra={
        'domain': payload.get('name'),
        'subdomain': payload.get('subdomain'),
        'record_type': payload.get('record_type'),
        'content': payload.get('content')
    })
    
    try:
        # Validate input data using Pydantic models
        logger.debug("Validating credentials and payload")
        credentials = APICredentials(**creds)
        dns_payload = DNSPayload(**payload)
        logger.debug("Credentials and payload validation successful")
        
        # Initialize Cloudflare client
        logger.debug("Initializing Cloudflare client")
        cf = Cloudflare(api_token=credentials.api_token)
        logger.debug("Cloudflare client initialized successfully")
        
        # Get zone ID for the domain
        logger.debug(f"Getting zone ID for domain: {dns_payload.name}")
        zone_id = await get_zone_id(cf, dns_payload.name)
        if not zone_id:
            error_msg = f"Could not find zone for domain: {dns_payload.name}"
            logger.error(error_msg)
            raise ValueError(error_msg)
        logger.debug(f"Found zone ID: {zone_id} for domain: {dns_payload.name}")
        
        # Create full DNS record name (subdomain.domain)
        record_name = f"{dns_payload.subdomain}.{dns_payload.name}"
        logger.debug(f"Full record name: {record_name}")
        
        # Check if record already exists
        logger.debug(f"Checking for existing {dns_payload.record_type} record: {record_name}")
        existing_record = await find_existing_record(
            cf, zone_id, record_name, dns_payload.record_type
        )
        if existing_record:
            logger.debug(f"Found existing record with ID: {existing_record.get('id')}")
        else:
            logger.debug("No existing record found")
        
        record_data = {
            "zone_id": zone_id,
            "name": record_name,
            "type": dns_payload.record_type,
            "content": dns_payload.content,
            "ttl": dns_payload.ttl,
            "comment": dns_payload.comment
        }
        
        if existing_record:
            # Update existing record
            logger.info(f"Updating existing {dns_payload.record_type} record for {record_name}", extra={
                'record_id': existing_record['id'],
                'record_name': record_name,
                'record_type': dns_payload.record_type,
                'new_content': dns_payload.content
            })
            cf.dns.records.edit(
                dns_record_id=existing_record['id'],
                **record_data
            )
            logger.info(f"Successfully updated DNS record: {record_name} -> {dns_payload.content}")
        else:
            # Create new record
            logger.info(f"Creating new {dns_payload.record_type} record for {record_name}", extra={
                'record_name': record_name,
                'record_type': dns_payload.record_type,
                'content': dns_payload.content,
                'ttl': dns_payload.ttl
            })
            cf.dns.records.create(**record_data)
            logger.info(f"Successfully created DNS record: {record_name} -> {dns_payload.content}")
            
    except Exception as e:
        logger.error(f"Error updating Cloudflare DNS: {str(e)}", extra={
            'domain': payload.get('name'),
            'subdomain': payload.get('subdomain'),
            'record_type': payload.get('record_type'),
            'error_type': type(e).__name__
        }, exc_info=True)
        raise


async def get_zone_id(cf: Cloudflare, domain: str) -> Optional[str]:
    """Get the zone ID for a given domain"""
    logger.debug(f"Getting zone ID for domain: {domain}")
    
    try:
        # List zones and find the one matching our domain
        logger.debug(f"Listing zones for exact match: {domain}")
        zones = cf.zones.list(name=domain)
        
        for zone in zones.result:
            if zone.name == domain:
                logger.debug(f"Found exact zone match: {zone.name} with ID: {zone.id}")
                return zone.id
                
        # If exact match not found, try finding by checking if domain is a subdomain
        # of any existing zone
        logger.debug(f"No exact match found, searching for parent zones for domain: {domain}")
        all_zones = cf.zones.list()
        for zone in all_zones.result:
            if domain.endswith(zone.name):
                logger.debug(f"Found parent zone match: {zone.name} with ID: {zone.id} for domain: {domain}")
                return zone.id
                
        logger.warning(f"No zone found for domain: {domain}")
        return None
    except Exception as e:
        logger.error(f"Error getting zone ID for domain {domain}: {str(e)}", extra={
            'domain': domain,
            'error_type': type(e).__name__
        }, exc_info=True)
        raise


async def find_existing_record(cf: Cloudflare, zone_id: str, record_name: str, record_type: str) -> Optional[Dict]:
    """Find an existing DNS record by name and type"""
    logger.debug(f"Searching for existing {record_type} record: {record_name} in zone: {zone_id}")
    
    try:
        # Use only zone_id for listing, then filter manually for better compatibility
        logger.debug(f"Listing all DNS records for zone: {zone_id}")
        records = cf.dns.records.list(zone_id=zone_id)
        
        # Filter records manually by name and type
        matching_records = []
        records_found = len(records.result) if records.result else 0
        logger.debug(f"Found {records_found} total records in zone, filtering for {record_type} records named {record_name}")
        
        for record in records.result:
            if record.name == record_name and record.type == record_type:
                logger.debug(f"Found matching record: ID={record.id}, name={record.name}, type={record.type}")
                matching_records.append(record)
        
        if matching_records:
            logger.debug(f"Returning first of {len(matching_records)} matching records")
            return matching_records[0].__dict__
        
        logger.debug(f"No existing {record_type} record found for {record_name}")
        return None
    except Exception as e:
        logger.error(f"Error finding existing record {record_name}: {str(e)}", extra={
            'zone_id': zone_id,
            'record_name': record_name,
            'record_type': record_type,
            'error_type': type(e).__name__
        }, exc_info=True)
        raise