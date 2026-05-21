from pathlib import Path
from datetime import datetime,timezone,timedelta
import pickle,json
import aiofiles
import os,sys
from global_var import global_var


async def load_short_time_mem() -> dict:
    """Load conversation history as a dict keyed by chat_id."""
    try:
        conver_history_plus: dict[str, list] = {}
        global_var.today_conver_path_plus = Path("memory/" + sys.argv[1]+"/memory_plus/"+str(datetime.now(timezone(timedelta(hours=3))).date())+".json").resolve()
        conver_path_plus_root = "memory/" + sys.argv[1]+"/memory_plus/"
        if Path("memory/" + sys.argv[1]+"/").resolve().is_dir():
            if not Path("memory/" + sys.argv[1]+"/"+"list.txt").resolve().exists():
                raise Exception("list.txt not found")
            with open(Path("memory/" + sys.argv[1]+"/"+"list.txt").resolve(), 'r',encoding="utf-8") as f:
                global_var.recent_conver = f.read().splitlines()
        else:
            return {}

        # Load today's file into today_conver_history_plus dict
        if global_var.recent_conver and global_var.recent_conver[0] == str(datetime.now(timezone(timedelta(hours=3))).date()):
            file_path = Path(conver_path_plus_root+global_var.recent_conver[0]+".json").resolve()
            if file_path.exists():
                with open(file_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    if isinstance(data, list):
                        # Old format: list → put in "default" key
                        global_var.today_conver_history_plus["default"] = data
                    else:
                        global_var.today_conver_history_plus = data

        # Load recent days into conver_history_plus dict
        for i in range(min(int(os.getenv("MEM_RETENTION_TIME", 3)), len(global_var.recent_conver))):
            idx = min(int(os.getenv("MEM_RETENTION_TIME", 3)), len(global_var.recent_conver)) - i - 1
            file_path = Path(conver_path_plus_root + global_var.recent_conver[idx] + ".json").resolve()
            if file_path.exists():
                with open(file_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    if isinstance(data, list):
                        # Old format: merge into "default"
                        if "default" not in conver_history_plus:
                            conver_history_plus["default"] = []
                        conver_history_plus["default"].extend(data)
                    else:
                        for cid, msgs in data.items():
                            if cid not in conver_history_plus:
                                conver_history_plus[cid] = []
                            conver_history_plus[cid].extend(msgs)

        return conver_history_plus

    except Exception as e:
        raise Exception(str(e))


async def save_conver_history():
    os.makedirs(Path("memory/" + sys.argv[1]+"/memory_plus").resolve(), exist_ok=True)
    async with aiofiles.open(global_var.today_conver_path_plus, 'w', encoding='utf-8') as f:
        await f.write(json.dumps(global_var.today_conver_history_plus, ensure_ascii=False, indent=4)+"\n")
    if global_var.recent_conver:
        if str(datetime.now(timezone(timedelta(hours=3))).date()) != global_var.recent_conver[0]:
            global_var.recent_conver=[str(datetime.now(timezone(timedelta(hours=3))).date())]+global_var.recent_conver
    else:
        global_var.recent_conver=[str(datetime.now(timezone(timedelta(hours=3))).date())]
    async with aiofiles.open(Path("memory/" + sys.argv[1]+"/list.txt").resolve(), 'w') as f:
        for item in global_var.recent_conver:
            await f.write(item+"\n")
