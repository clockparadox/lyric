import asyncio
import json
from typing import Any
from mcp.server import Server, NotificationOptions
from mcp.server.models import InitializationOptions
import mcp.server.stdio
import mcp.types as types
import sys
import os
current_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.dirname(current_dir)
grandparent_dir = os.path.dirname(parent_dir)

# 将目标文件所在目录添加到系统路径
target_dir = grandparent_dir
sys.path.insert(0, target_dir)
from searchmem import Searchmem

from dotenv import load_dotenv
load_dotenv("../../.env")
# 初始化Searchmem实例
searchmem = Searchmem()

# 创建MCP服务器实例
server = Server("graph-database-mcp")
days = os.getenv("MEM_RETENTION_TIME", "3")
@server.list_tools()
async def handle_list_tools() -> list[types.Tool]:
    """列出可用的工具"""
    return [
        types.Tool(
            name="query_graph",
            description=f"使用自然语言查询二级记忆图数据库，包含你{days}天之前的所有记忆,如果Hiry提及了某个事件或人物，查询时请包含该事件或人物",
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "自然语言问题或关键词"
                    }
                },
                "required": ["query"]
            }
        )
    ]

@server.call_tool()
async def handle_call_tool(
    name: str, 
    arguments: dict[str, Any] | None
) -> list[types.TextContent]:
    """处理工具调用"""
    if name != "query_graph":
        raise ValueError(f"Unknown tool: {name}")
    
    if not arguments or "query" not in arguments:
        raise ValueError("Missing required argument: query")
    
    query = arguments["query"]
    
    try:
        # 调用searchmem进行查询
        result = searchmem.query(query)
        
        # 返回结果
        return [types.TextContent(
            type="text",
            text=str(result)
        )]
    except Exception as e:
        return [types.TextContent(
            type="text",
            text=f"查询失败: {str(e)}"
        )]

async def main():
    """主函数"""
    async with mcp.server.stdio.stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            InitializationOptions(
                server_name="graph-database-mcp",
                server_version="0.1.0",
                capabilities=server.get_capabilities(
                    notification_options=NotificationOptions(),
                    experimental_capabilities={},
                ),
            ),
        )

if __name__ == "__main__":
    asyncio.run(main())