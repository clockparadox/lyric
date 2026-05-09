#!/usr/bin/env python3
"""
Home Assistant MCP Server - 优化版
专注于设备状态，过滤系统内部实体
"""

import asyncio
import json
import os
from typing import Any, Dict, List, Optional
from datetime import datetime, timedelta

import aiohttp
import mcp.server.stdio
import mcp.types as types
from mcp.server import Server, NotificationOptions
from mcp.server.models import InitializationOptions


class HomeAssistantMCP:
    """Home Assistant MCP 服务器实现"""
    
    def __init__(self):
        self.server = Server("home-assistant-mcp")
        self.ha_url = os.getenv("HA_URL", "http://localhost:8123")
        self.ha_token = os.getenv("HA_TOKEN", "")
        self.session: Optional[aiohttp.ClientSession] = None
        
        if not self.ha_token:
            print("警告: HA_TOKEN 环境变量未设置")
        
        self._register_handlers()
    
    def _is_user_entity(self, entity_id: str) -> bool:
        """判断是否为用户实体的设备（过滤系统内部实体）"""
        # 需要过滤的域（系统/内部/通知相关）
        filtered_domains = [
            'automation', 'script', 'zone', 'person', 'group',
            'input_boolean', 'input_text', 'input_number', 'input_select',
            'input_datetime', 'counter', 'timer', 'binary_sensor',
            'sensor', 'update', 'persistent_notification', 'scene',
            'schedule', 'todo', 'shopping_list', 'conversation',
            'diagnostics', 'homeassistant', 'configurator', 'device_tracker'
        ]
        
        # 特殊前缀的过滤
        if entity_id.startswith('sensor.'):
            # 保留部分重要的传感器
            important_sensors = ['temperature', 'humidity', 'motion', 'door', 'window', 'power', 'energy']
            entity_name = entity_id.split('.', 1)[1].lower()
            # 如果传感器名称包含重要关键词，保留
            if any(keyword in entity_name for keyword in important_sensors):
                return True
            # 否则过滤掉（温度、湿度等传感器通常保留）
            # 这里放宽一点：过滤掉update相关的传感器
            if 'update' in entity_name or 'last_boot' in entity_name or 'version' in entity_name:
                return False
            return True  # 其他传感器保留
        
        # 用户可控的设备域（保留）
        user_domains = [
            'light', 'switch', 'cover', 'climate', 'media_player',
            'fan', 'vacuum', 'lock', 'alarm_control_panel', 'camera',
            'water_heater', 'humidifier', 'remote', 'button', 'select',
            'number', 'scene', 'script'
        ]
        
        domain = entity_id.split('.', 1)[0]
        
        # 如果是用户设备域，保留
        if domain in user_domains:
            return True
        
        # 如果是被过滤的域，排除
        if domain in filtered_domains:
            return False
        
        # 默认保留
        return True
    
    def _is_update_entity(self, entity_id: str, attributes: Dict = None) -> bool:
        """判断是否为更新相关的实体"""
        if entity_id.startswith('update.'):
            return True
        if entity_id.startswith('sensor.'):
            entity_name = entity_id.split('.', 1)[1].lower()
            update_keywords = ['update', 'version', 'new_version', 'upgrade', 'outdated']
            if any(keyword in entity_name for keyword in update_keywords):
                return True
        if attributes:
            device_class = attributes.get('device_class', '').lower()
            if device_class in ['update', 'problem']:
                return True
        return False
    
    def _format_state_for_display(self, state: Dict) -> Dict:
        """格式化状态，过滤掉更新信息"""
        entity_id = state.get("entity_id", "")
        attributes = state.get("attributes", {})
        
        # 如果是更新实体，跳过
        if self._is_update_entity(entity_id, attributes):
            return None
        
        # 如果不是用户实体，跳过
        if not self._is_user_entity(entity_id):
            return None
        
        # 提取友好名称
        friendly_name = attributes.get("friendly_name", entity_id.split('.', 1)[1])
        
        return {
            "entity_id": entity_id,
            "name": friendly_name,
            "state": state.get("state"),
            "domain": entity_id.split('.', 1)[0],
            "attributes": {
                "brightness": attributes.get("brightness"),
                "temperature": attributes.get("temperature"),
                "humidity": attributes.get("humidity"),
                "volume": attributes.get("volume_level"),
                "media_title": attributes.get("media_title"),
                # 只保留有用的属性，过滤掉系统信息
            }
        }
    
    def _register_handlers(self):
        """注册所有 MCP 处理器"""
        
        @self.server.list_tools()
        async def list_tools() -> List[types.Tool]:
            """列出所有可用的工具"""
            return [
                types.Tool(
                    name="ha_get_device_states",
                    description="获取Home Assistant中所有用户设备的状态（灯光、开关、窗帘、空调等），自动过滤系统通知和更新提示",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "domain": {
                                "type": "string",
                                "description": "可选，只获取特定域的设备，如 'light', 'switch', 'climate'"
                            },
                            "room": {
                                "type": "string",
                                "description": "可选，按区域筛选设备"
                            }
                        }
                    }
                ),
                types.Tool(
                    name="ha_control_device",
                    description="控制Home Assistant中的设备,氛围灯的entity_id为'switch.my_device_1',顶灯的entity_id为'switch.my_device_2' ",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "entity_id": {
                                "type": "string",
                                "description": "设备实体ID，如 'light.living_room'"
                            },
                            "command": {
                                "type": "string",
                                "description": "控制命令: 'turn_on', 'turn_off', 'toggle'"
                            },
                            "parameters": {
                                "type": "object",
                                "description": "额外参数，如亮度、温度等",
                                "additionalProperties": True
                            }
                        },
                        "required": ["entity_id", "command"]
                    }
                ),
                # types.Tool(
                #     name="ha_get_room_status",
                #     description="获取特定房间所有设备的状态",
                #     inputSchema={
                #         "type": "object",
                #         "properties": {
                #             "room_name": {
                #                 "type": "string",
                #                 "description": "房间名称，如 'living_room', 'bedroom'"
                #             }
                #         },
                #         "required": ["room_name"]
                #     }
                # ),
                # types.Tool(
                #     name="ha_get_device_info",
                #     description="获取单个设备的详细信息,氛围灯的entity_id为'switch.my_device_1',顶灯的entity_id为'switch.my_device_2' ",
                #     inputSchema={
                #         "type": "object",
                #         "properties": {
                #             "entity_id": {
                #                 "type": "string",
                #                 "description": "设备实体ID"
                #             }
                #         },
                #         "required": ["entity_id"]
                #     }
                # ),
            ]
        
        @self.server.call_tool()
        async def call_tool(name: str, arguments: Any) -> List[types.TextContent]:
            """处理工具调用"""
            try:
                if name == "ha_get_device_states":
                    result = await self.get_device_states(
                        arguments.get("domain"),
                        arguments.get("room")
                    )
                elif name == "ha_control_device":
                    result = await self.control_device(
                        arguments["entity_id"],
                        arguments["command"],
                        arguments.get("parameters", {})
                    )
                elif name == "ha_get_room_status":
                    result = await self.get_room_status(arguments["room_name"])
                elif name == "ha_get_device_info":
                    result = await self.get_device_info(arguments["entity_id"])
                else:
                    return [types.TextContent(
                        type="text",
                        text=f"未知工具: {name}"
                    )]
                
                # 确保返回格式清晰，不包含系统信息
                response_text = self._format_response_for_llm(name, result)
                return [types.TextContent(
                    type="text",
                    text=response_text
                )]
            except Exception as e:
                return [types.TextContent(
                    type="text",
                    text=f"操作失败: {str(e)}"
                )]
    
    def _format_response_for_llm(self, tool_name: str, result: Any) -> str:
        """格式化返回给LLM的响应，确保LLM能正确理解"""
        if tool_name == "ha_get_device_states":
            devices = result.get("devices", [])
            if not devices:
                return "当前没有找到任何设备。"
            
            # 按域分组显示
            grouped = {}
            for device in devices:
                domain = device.get("domain", "unknown")
                if domain not in grouped:
                    grouped[domain] = []
                grouped[domain].append(f"  - {device['name']}: {device['state']}")
            
            output = [f"共找到 {len(devices)} 个设备："]
            for domain, items in grouped.items():
                output.append(f"\n{domain.upper()}:")
                output.extend(items)
            
            return "\n".join(output)
        
        elif tool_name == "ha_control_device":
            return f"✅ {result.get('message', '操作成功')}\n设备: {result.get('entity_id')}\n状态: {result.get('state')}"
        
        elif tool_name == "ha_get_room_status":
            return result.get("text", "未找到该房间的设备")
        
        elif tool_name == "ha_get_device_info":
            return json.dumps(result, indent=2, ensure_ascii=False)
        
        return json.dumps(result, indent=2, ensure_ascii=False)
    
    async def ensure_session(self):
        """确保 HTTP 会话存在"""
        if self.session is None or self.session.closed:
            self.session = aiohttp.ClientSession()
    
    def _get_headers(self) -> Dict[str, str]:
        """获取 HA API 请求头"""
        return {
            "Authorization": f"Bearer {self.ha_token}",
            "Content-Type": "application/json",
        }
    
    async def get_device_states(self, domain: str = None, room: str = None) -> Dict:
        """获取设备状态，过滤系统实体"""
        await self.ensure_session()
        
        url = f"{self.ha_url}/api/states"
        
        async with self.session.get(url, headers=self._get_headers()) as resp:
            if resp.status == 200:
                all_states = await resp.json()
                
                devices = []
                for state in all_states:
                    formatted = self._format_state_for_display(state)
                    if formatted is None:
                        continue
                    
                    # 按域筛选
                    if domain and formatted["domain"] != domain:
                        continue
                    
                    # 按房间筛选（基于friendly_name或area）
                    if room:
                        name_lower = formatted["name"].lower()
                        entity_lower = formatted["entity_id"].lower()
                        room_lower = room.lower()
                        if room_lower not in name_lower and room_lower not in entity_lower:
                            continue
                    
                    devices.append(formatted)
                
                return {
                    "total": len(devices),
                    "devices": devices
                }
            else:
                raise Exception(f"API错误: {resp.status}")
    
    async def control_device(self, entity_id: str, command: str, parameters: Dict = None) -> Dict:
        """控制设备"""
        await self.ensure_session()
        
        if parameters is None:
            parameters = {}
        
        # 解析命令
        domain = entity_id.split('.', 1)[0]
        
        # 标准服务映射
        service_map = {
            "turn_on": f"{domain}/turn_on",
            "turn_off": f"{domain}/turn_off",
            "toggle": f"{domain}/toggle"
        }
        
        if command not in service_map:
            # 支持自定义服务
            service_path = f"{domain}/{command}"
        else:
            service_path = service_map[command]
        
        # 准备服务数据
        service_data = {"entity_id": entity_id}
        service_data.update(parameters)
        
        url = f"{self.ha_url}/api/services/{service_path}"
        
        async with self.session.post(url, 
                                    headers=self._get_headers(),
                                    json=service_data) as resp:
            if resp.status == 200:
                # 获取操作后的状态
                await asyncio.sleep(0.5)  # 等待状态更新
                state_url = f"{self.ha_url}/api/states/{entity_id}"
                async with self.session.get(state_url, headers=self._get_headers()) as state_resp:
                    current_state = await state_resp.json() if state_resp.status == 200 else {}
                
                return {
                    "success": True,
                    "message": f"已执行 {command} 命令",
                    "entity_id": entity_id,
                    "state": current_state.get("state", "unknown")
                }
            else:
                error_text = await resp.text()
                raise Exception(f"控制失败: {resp.status} - {error_text}")
    
    async def get_room_status(self, room_name: str) -> Dict:
        """获取房间状态"""
        await self.ensure_session()
        
        url = f"{self.ha_url}/api/states"
        
        async with self.session.get(url, headers=self._get_headers()) as resp:
            if resp.status == 200:
                all_states = await resp.json()
                
                room_devices = []
                room_lower = room_name.lower()
                
                for state in all_states:
                    formatted = self._format_state_for_display(state)
                    if formatted is None:
                        continue
                    
                    # 检查是否属于该房间
                    name_lower = formatted["name"].lower()
                    entity_lower = formatted["entity_id"].lower()
                    
                    if room_lower in name_lower or room_lower in entity_lower:
                        room_devices.append(formatted)
                
                if room_devices:
                    # 格式化输出
                    output_lines = [f"🏠 {room_name} 房间设备状态："]
                    for device in room_devices:
                        output_lines.append(f"  • {device['name']}: {device['state']}")
                    
                    return {
                        "text": "\n".join(output_lines),
                        "devices": room_devices
                    }
                else:
                    return {
                        "text": f"未找到 {room_name} 房间的设备"
                    }
            else:
                raise Exception(f"API错误: {resp.status}")
    
    async def get_device_info(self, entity_id: str) -> Dict:
        """获取设备详细信息"""
        await self.ensure_session()
        
        url = f"{self.ha_url}/api/states/{entity_id}"
        
        async with self.session.get(url, headers=self._get_headers()) as resp:
            if resp.status == 200:
                state = await resp.json()
                return self._format_state_for_display(state) or {"error": "设备不存在或已被过滤"}
            else:
                raise Exception(f"获取失败: {resp.status}")
    
    async def cleanup(self):
        """清理资源"""
        if self.session and not self.session.closed:
            await self.session.close()
    
    async def run(self):
        """运行 MCP 服务器"""
        async with mcp.server.stdio.stdio_server() as (read_stream, write_stream):
            await self.server.run(
                read_stream,
                write_stream,
                InitializationOptions(
                    server_name="home-assistant-mcp",
                    server_version="0.2.0",
                    capabilities=self.server.get_capabilities(
                        notification_options=NotificationOptions(),
                        experimental_capabilities={},
                    ),
                ),
            )


async def main():
    """主函数"""
    mcp_server = HomeAssistantMCP()
    try:
        await mcp_server.run()
    finally:
        await mcp_server.cleanup()


if __name__ == "__main__":
    asyncio.run(main())