import os
from fastapi import FastAPI, HTTPException
from global_var import global_var
from classes import ChatCompletionRequest
import time
from extract import Extractor
from sl import save_conver_history
from mcp_client.client import create_chat_completion
async def chat_completions_imp(request: ChatCompletionRequest):
    try:
        chat_id = str(request.chat_id) if request.chat_id is not None else "default"

        # Touch proactive timer: real user message resets idle clock
        if request.user_id and request.user_id != "system":
            from proactive import touch
            touch()

        # Ensure per-chat history lists exist
        if chat_id not in global_var.conver_history_plus:
            global_var.conver_history_plus[chat_id] = []
        if chat_id not in global_var.today_conver_history_plus:
            global_var.today_conver_history_plus[chat_id] = []

        global_var.conver_history_plus[chat_id].append({
                        "role": "user", "content": request.messages[-1].content
                    })
        global_var.today_conver_history_plus[chat_id].append({
                        "role": "user", "content": request.messages[-1].content
                    })
        presend:ChatCompletionRequest =ChatCompletionRequest (
            model=request.model,
            messages = global_var.conver_history_plus[chat_id],
            temperature=request.temperature,
            top_p=request.top_p,
            n=request.n,
            stream=False,
            stop=request.stop,
            max_tokens=request.max_tokens,
            presence_penalty=request.presence_penalty,
            frequency_penalty=request.frequency_penalty,
            user=request.user,
            chat_id=request.chat_id,
            is_admin=request.is_admin,
            user_id=request.user_id,
        )
        decider_response = await create_chat_completion(presend)

        decider_response_content = decider_response.choices[0].message.content
        await save_conver_history()
        emo, content_rm_mem_emo = Extractor()._extract_emo_from_content(decider_response_content)
        think, content_clean = Extractor()._extract_think_from_content(content_rm_mem_emo)
        # If AI requested a sticker, pass the emo tag back so frontend can pick the right one
        if "<photo>" in decider_response_content and emo:
            content_clean = f"<emo>{emo}</emo><photo>{content_clean}"
        if think:   
            global_var.inf += think + "\n"
        return content_clean

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))