from global_var import global_var
import aiofiles
from searchmem import Searchmem
from mcp_client.client import MCPClientAPI,init_mcp_client
from sl import load_short_time_mem
from memorize import Memorize
from async_rwa import AsyncRWA
from datetime import datetime,timedelta,timezone
import sys,os
from pathlib import Path
import os
from dotenv import load_dotenv

load_dotenv()
async def init():
    global_var.searchmem = Searchmem()
    global_var.mcp_client=MCPClientAPI()
    await init_mcp_client()

    data = ""
    lastupdate = ""
    global_var.conver_history_plus = await load_short_time_mem()
    if (len(global_var.recent_conver)>=int(os.getenv("MEM_RETENTION_TIME",3))):
        if (str(datetime.now(timezone(timedelta(hours=3))).date()) not in global_var.recent_conver[0]):
            if Path("memory/" + sys.argv[1]+"/.lastupdate").resolve().exists():
                async with aiofiles.open(Path("memory/" + sys.argv[1]+"/.lastupdate").resolve(), 'r') as f:
                    lastupdate = await f.read()
                if ((lastupdate not in global_var.recent_conver[:(int(os.getenv("MEM_RETENTION_TIME",3))-1)]) and (lastupdate < global_var.recent_conver[0])):
                    mem = Memorize()
                    for i in range(min(int(os.getenv("MEM_RETENTION_TIME",3)), len(global_var.recent_conver))):
                        with open(Path("memory/" + sys.argv[1]+"/memory_plus/"+global_var.recent_conver[i]+".json").resolve(), 'r', encoding='utf-8') as f:
                            data += f.read()
                    try:
                        response = await mem.create_from_str(data)
                        if response["status"]=="success":
                            async with aiofiles.open(Path("memory/" + sys.argv[1]+"/.lastupdate").resolve(), 'w') as f:
                                await f.write(str(datetime.now(timezone(timedelta(hours=3))).date()))
                    except Exception as e:
                        print(e)
                    print(response)
            else:
                mem = Memorize()
                for i in range(len(global_var.recent_conver)):
                    with open(Path("memory/" + sys.argv[1]+"/memory_plus/"+global_var.recent_conver[i]+".json").resolve(), 'r', encoding='utf-8') as f:
                        data += f.read()
                data=data.replace("user",os.getenv("USERNAME","user"))
                data=data.replace("assistant",os.getenv("ASSISTANT_NAME","lyric"))
                try:
                    response = await mem.create_from_str(data)
                    if response["status"]=="success":
                        async with aiofiles.open(Path("memory/" + sys.argv[1]+"/.lastupdate").resolve(), 'w') as f:
                            await f.write(str(datetime.now(timezone(timedelta(hours=3))).date()))

                    print(response)
                except Exception as e:
                    print(e)


async def close():
    global_var.searchmem.close()
    if global_var.mcp_client:
        await global_var.mcp_client.cleanup()
