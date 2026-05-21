class GlobalVar():
    def __init__(self):
        self.today_conver_path_plus = None
        self.mcp_client = None
        self.inf = ""
        # Per-chat conversation histories, keyed by chat_id (str)
        self.conver_history_plus: dict[str, list] = {}
        self.today_conver_history_plus: dict[str, list] = {}
        self.searchmem = None
        self.recent_conver = []
        # Frontend-registered callback for status messages (e.g. "正在回忆")
        # Signature: async def callback(chat_id: str, text: str) -> None
        self.status_callback = None

global_var=GlobalVar()