# # agent.py - Run by independent operators

# import asyncio
# from fastapi import FastAPI
# import httpx
# from cloudflare import Cloudflare  # or boto3 for Route53

# class DNSAgent:
#     def __init__(self, starknet_address: str, private_key: str):
#         self.address = starknet_address
#         self.private_key = private_key
#         self.app = FastAPI()
#         self.setup_routes()
    
#     def setup_routes(self):
#         @self.app.post("/tasks")
#         async def receive_task(task_id: str, api_endpoint: str):
#             """Receive new task from API"""
#             asyncio.create_task(self.process_task(task_id, api_endpoint))
#             return {"status": "accepted"}
    
#     async def process_task(self, task_id: str, api_endpoint: str):
#         """Process DNS update task"""
#         # Get task details from API
#         async with httpx.AsyncClient() as client:
#             # Get task details
#             task = await client.get(f"{api_endpoint}/internal/tasks/{task_id}")
            
#             # Get domain credentials (encrypted)
#             domain = await client.get(
#                 f"{api_endpoint}/internal/domains/{task['domain_id']}",
#                 headers={"X-Agent-Signature": self.sign_request()}
#             )
        
#         # Decrypt credentials
#         credentials = decrypt_credentials(domain['api_credentials'])
        
#         # Update DNS based on provider
#         if domain['dns_provider'] == 'cloudflare':
#             await self.update_cloudflare(
#                 credentials,
#                 task['subdomain'],
#                 task['dns_records']
#             )
#         elif domain['dns_provider'] == 'route53':
#             await self.update_route53(
#                 credentials,
#                 task['subdomain'],
#                 task['dns_records']
#             )
        
#         # Mark task complete
#         await client.post(
#             f"{api_endpoint}/api/v1/agents/tasks/{task_id}/complete",
#             json={
#                 "proof": {"verified": True},
#                 "agent_signature": self.sign_request()
#             }
#         )
    
#     async def update_cloudflare(self, creds, subdomain, records):
#         """Update Cloudflare DNS"""
#         cf = Cloudflare(api_token=creds['api_token'])
#         zone_id = creds['zone_id']
        
#         for record in records:
#             cf.dns.records.create(
#                 zone_id=zone_id,
#                 name=subdomain,
#                 type=record['type'],
#                 content=record['value'],
#                 ttl=record.get('ttl', 300)
#             )
    
#     async def register_on_chain(self):
#         """Register agent on Starknet"""
#         # Call contract to register
#         pass
    
#     def run(self):
#         """Start agent server"""
#         import uvicorn
#         uvicorn.run(self.app, host="0.0.0.0", port=8000)

# # Run agent
# if __name__ == "__main__":
#     agent = DNSAgent(
#         starknet_address="0x123...",
#         private_key="xxx"
#     )
#     asyncio.run(agent.register_on_chain())
#     agent.run()