from classes import MemRequest
from memorize import Memorize
from pathlib import Path
async def mem_imp(request: MemRequest):
    if request.file.endswith('.txt') or request.file.endswith('.json'):
        mem_path = Path(request.file).resolve()
        mem = Memorize()
        response = await mem.create(mem_path)
        return {"response": response}
    else:
        return {"error": "file type not supported"}