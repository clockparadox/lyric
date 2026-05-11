import os
import sys
import tempfile
import pytest
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src", "back"))

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test_token")
os.environ.setdefault("TELEGRAM_BASE_URL", "https://api.telegram.org")
os.environ.setdefault("TELEGRAM_SSL_VERIFY", "false")
os.environ.setdefault("CHAT_API_URL", "http://localhost:8000/chat")
os.environ.setdefault("VOICE", "0")
os.environ.setdefault("TEMP_DIR", "./temp_test_files")
os.environ.setdefault("SEND_DIR", "./send_test_files")

mock_funasr = MagicMock()
sys.modules["funasr"] = mock_funasr
sys.modules["funasr.auto.auto_model"] = MagicMock()
mock_markitdown = MagicMock()
sys.modules["markitdown"] = mock_markitdown
sys.modules["markitdown._markitdown"] = MagicMock()

import telebot
from telebot import (
    md_to_plain_via_html,
    encode_local_image,
    extract_file_info,
    get_updates,
)


class TestMdToPlain:
    def test_bold_text(self):
        result = md_to_plain_via_html("**hello**")
        assert "hello" in result

    def test_italic_text(self):
        result = md_to_plain_via_html("*world*")
        assert "world" in result

    def test_plain_text(self):
        result = md_to_plain_via_html("plain text")
        assert result.strip() == "plain text"

    def test_link(self):
        result = md_to_plain_via_html("[link](https://example.com)")
        assert "link" in result

    def test_empty(self):
        result = md_to_plain_via_html("")
        assert result.strip() == ""


class TestEncodeLocalImage:
    def test_encode_jpg(self):
        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as f:
            f.write(b"\xff\xd8\xff\xe0")
            temp_path = f.name
        try:
            result = encode_local_image(temp_path)
            assert result.startswith("data:image/jpeg;base64,")
        finally:
            os.unlink(temp_path)

    def test_encode_png(self):
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            f.write(b"\x89PNG\r\n\x1a\n")
            temp_path = f.name
        try:
            result = encode_local_image(temp_path)
            assert result.startswith("data:image/png;base64,")
        finally:
            os.unlink(temp_path)

    def test_encode_webp(self):
        with tempfile.NamedTemporaryFile(suffix=".webp", delete=False) as f:
            f.write(b"RIFF....WEBP")
            temp_path = f.name
        try:
            result = encode_local_image(temp_path)
            assert result.startswith("data:image/webp;base64,")
        finally:
            os.unlink(temp_path)


class TestExtractFileInfo:
    def test_extract_document(self):
        message = {
            "document": {
                "file_id": "doc123",
                "file_name": "test.pdf",
                "file_size": 1024,
                "mime_type": "application/pdf",
            },
            "caption": "a document",
        }
        result = extract_file_info(message)
        assert result["file_type"] == "document"
        assert result["file_id"] == "doc123"
        assert result["file_name"] == "test.pdf"
        assert result["mime_type"] == "application/pdf"
        assert result["caption"] == "a document"

    def test_extract_voice(self):
        message = {
            "voice": {
                "file_id": "voice123",
                "file_size": 512,
                "duration": 30,
            },
            "caption": "a voice message",
        }
        with patch("time.time", return_value=1234567890):
            result = extract_file_info(message)
        assert result["file_type"] == "voice"
        assert result["file_id"] == "voice123"
        assert "voice_1234567890.ogg" in result["file_name"]
        assert result["caption"] == "a voice message"

    def test_extract_audio(self):
        message = {
            "audio": {
                "file_id": "audio123",
                "file_size": 2048,
                "duration": 120,
                "performer": "Artist",
                "title": "Song",
                "file_name": "song.mp3",
            },
        }
        result = extract_file_info(message)
        assert result["file_type"] == "audio"
        assert result["file_id"] == "audio123"
        assert result["file_name"] == "song.mp3"
        assert result["title"] == "Song"
        assert result["performer"] == "Artist"

    def test_extract_photo(self):
        message = {
            "photo": [
                {
                    "file_id": "photo_small",
                    "file_unique_id": "uniq1",
                    "width": 100,
                    "height": 100,
                    "file_size": 200,
                },
                {
                    "file_id": "photo_large",
                    "file_unique_id": "uniq2",
                    "width": 1024,
                    "height": 768,
                    "file_size": 2000,
                },
            ],
            "caption": "a photo",
        }
        result = extract_file_info(message)
        assert result["file_type"] == "photo"
        assert result["caption"] == "a photo"

    def test_extract_no_file(self):
        message = {"text": "hello", "chat": {"id": 123}}
        result = extract_file_info(message)
        assert result is None


class TestGetUpdatesUrl:
    def test_api_url_constructed_correctly(self):
        assert "api.telegram.org" in telebot.TELEGRAM_API_URL
        assert "bot" in telebot.TELEGRAM_API_URL
        assert "/test_token" not in telebot.TELEGRAM_API_URL
        assert "test_token" in telebot.TELEGRAM_API_URL

    def test_file_url_constructed_correctly(self):
        assert "/file/bot" in telebot.TELEGRAM_FILE_URL
        assert "test_token" in telebot.TELEGRAM_FILE_URL

    def test_ssl_verify_config(self):
        assert telebot.TELEGRAM_SSL_VERIFY is False

    @patch.object(telebot.telegram_session, "get")
    def test_get_updates_request_structure(self, mock_get):
        mock_response = MagicMock()
        mock_response.json.return_value = {"ok": True, "result": []}
        mock_response.raise_for_status.return_value = None
        mock_get.return_value = mock_response

        result = get_updates()
        assert result["ok"] is True
        args, kwargs = mock_get.call_args
        assert kwargs["verify"] is False
        assert kwargs["timeout"] == (10, telebot.POLLING_TIMEOUT + 30)


def test_tokens():
    assert telebot.TELEGRAM_TOKEN == "test_token"
