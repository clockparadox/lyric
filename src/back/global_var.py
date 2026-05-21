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

global_var=GlobalVar()