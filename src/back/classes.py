from pydantic import BaseModel
from typing import List, Literal, Optional, Union,Dict

class MemRequest(BaseModel):
    file: str

# class TextContent(BaseModel):
#     type: Literal["text"]
#     text: str

# class ImageContent(BaseModel):
#     type: Literal["image_url"]
#     image_url: dict 

class ChatMessage(BaseModel):
    """聊天消息"""
    role: str
    content: Optional[Union[str, List[Dict]]] = None
    tool_calls: Optional[List[Dict]] = None
    tool_call_id: Optional[str] = None
    name: Optional[str] = None
    reasoning_content: Optional[str] = None
class ChatCompletionRequest(BaseModel):
    model: Optional[str] = "None"
    messages: List[ChatMessage]
    temperature: Optional[float] = 0.8
    top_p: Optional[float] = 0.9
    n: Optional[int] = 1
    stream: Optional[bool] = False
    stop: Optional[Union[str, List[str]]] = None
    max_tokens: Optional[int] = None
    presence_penalty: Optional[float] = 0
    frequency_penalty: Optional[float] = 0
    user: Optional[str] = None
    chat_id: Optional[Union[int, str]] = None
    is_admin: Optional[bool] = False
    user_id: Optional[str] = None