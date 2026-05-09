import aiofiles
class AsyncRWA:
    async def async_append(self, filename: str, content: str):
        async with aiofiles.open(filename, 'a', encoding='utf-8') as f:
            await f.write(content)
        return True
    async def async_write(self, filename: str, content: str):
        async with aiofiles.open(filename, 'w', encoding='utf-8') as f:
            await f.write(content)
        return True
    async def async_read(self, filename: str):
        async with aiofiles.open(filename, 'r', encoding='utf-8') as f:
            content = await f.read()
        return content
