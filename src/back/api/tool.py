from fastapi import HTTPException
from global_var import global_var

async def get_tools_imp():
    """获取工具列表"""
    if global_var.mcp_client is None:
        raise HTTPException(status_code=503, detail="MCP客户端未初始化")
    
    tools = []
    for tool in global_var.mcp_client.available_tools:
        tools.append({
            "name": tool["function"]["name"],
            "description": tool["function"]["description"],
            "parameters": tool["function"]["parameters"]
        })
    
    return {"tools": tools, "count": len(tools)}