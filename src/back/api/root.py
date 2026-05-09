async def root_imp():
    return {
        "status": "healthy",
        "name": "Hiry MCP Server API",
        "version": "1.0.0",
        "description": "兼容OpenAI API格式的多工具AI助手",
        "model": "hiry",
        "endpoints": [
            {"path": "/", "method": "GET", "description": "API信息"},
            {"path": "/v1/chat/completions", "method": "POST", "description": "聊天完成接口"},
            {"path": "/v1/models", "method": "GET", "description": "模型列表"},
            {"path": "/v1/servers", "method": "GET", "description": "服务器列表"},
            {"path": "/v1/tools", "method": "GET", "description": "工具列表"}
        ]
    }