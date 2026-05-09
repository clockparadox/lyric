import re
import os

from dotenv import load_dotenv
load_dotenv()
USERNAME=os.getenv("USERNAME")
ASSISTANT=os.getenv("ASSISTANT_NAME")
class Extractor:

    def _parse_tools_from_text(self, text: str):
        if not text:
            return None

        pattern = r'<tools>'
        matches = re.findall(pattern, text)

        if not matches:
            return None

        return "1"

    def _extract_tools_from_content(self, content: str):
        """工具调用"""
        if not content:
            return [], ""

        tools = self._parse_tools_from_text(content)

        if tools:
            cleaned_content = re.sub(
                r'<tools>', '', content).strip()
            return tools, cleaned_content

        return "", content
    def _parse_mem_from_text(self, text: str):
        if not text:
            return None
        pattern = r'<mem>([\s\S]*?)</mem>'
        matches = re.findall(pattern, text)

        if not matches:
            return None

        else:
            return matches[0].strip()

    def _extract_mem_from_content(self, content: str):
        """记忆"""
        if not content:
            return "", ""

        mem = self._parse_mem_from_text(content)

        if mem:
            cleaned_content = re.sub(
                r'<mem>[\s\S]*?</mem>', '', content).strip()
            return mem, cleaned_content

        return "", content
    def _parse_query_from_text(self, text: str):
        if not text:
            return None
        pattern = r'<query>([\s\S]*?)</query>'
        matches = re.findall(pattern, text)

        if not matches:
            return None

        else:
            return matches[0].strip()

    def _extract_query_from_content(self, content: str):
        """查询"""
        if not content:
            return "", ""

        query = self._parse_query_from_text(content)

        if query:
            cleaned_content = re.sub(
                r'<query>[\s\S]*?</query>', '', content).strip()
            return query, cleaned_content

        return "", content
    
    def _parse_emo_from_text(self, text: str):
        if not text:
            return None
        pattern = r'<emo>([\s\S]*?)</emo>'
        matches = re.findall(pattern, text)

        if not matches:
            return None

        else:
            return matches[0].strip()

    def _extract_emo_from_content(self, content: str):
        """情感"""
        if not content:
            return "", ""

        emo = self._parse_emo_from_text(content)

        if emo:
            cleaned_content = re.sub(
                r'<emo>[\s\S]*?</emo>', '', content).strip()
            return emo, cleaned_content

        return "", content
    def _parse_think_from_text(self, text: str):
        if not text:
            return None
        pattern = r'<inf>([\s\S]*?)</inf>'
        matches = re.findall(pattern, text)

        if not matches:
            return None

        else:
            return matches[0].strip()

    def _extract_think_from_content(self, content: str):
        """思考"""
        if not content:
            return "", ""

        think = self._parse_think_from_text(content)

        if think:
            cleaned_content = re.sub(
                r'<inf>[\s\S]*?</inf>', '', content).strip()
            return think, cleaned_content

        return "", content
    def _parse_photo_from_content(self, text: str):
        if not text:
            return None
        pattern = r'<photo>'
        matches = re.findall(pattern, text)

        if not matches:
            return False

        else:
            return True
def main(content: str):
    extractor = Extractor()
    return extractor._extract_mem_from_content(content)
if __name__ == "__main__":
    content = "114514<mem>你好</mem>1919810"
    print(main(content))