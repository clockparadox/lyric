from fastapi import HTTPException
async def get_servers_imp(mcp_client):
    if mcp_client is None:
        raise HTTPException(status_code=503, detail="MCP客户端未初始化")
    
    servers = []
    for name, info in mcp_client.servers.items():
        servers.append({
            "name": name,
            "tools": [tool.name for tool in info.tools],
            "tool_count": len(info.tools),
            "status": "connected"
        })
    
    return {"servers": servers, "count": len(servers)}