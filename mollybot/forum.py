"""Read the official MapleStory Idle forum through the JSON API its web pages use."""
from __future__ import annotations

import json
import urllib.request

API = "https://forum.nexon.com/api/v1"
HEADERS = {"User-Agent": "MollyBot (guild reminders, 1.0)", "Accept": "application/json"}


def _get(url: str) -> dict:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def threads(community: str, board: int, page_size: int = 15) -> list[dict]:
    data = _get(f"{API}/board/{board}/threads?alias={community}&pageNo=1&paginationType=PAGING"
                f"&pageSize={page_size}&blockSize=5&hideType=WEB")
    return data.get("threads", [])


def thread(community: str, thread_id: str) -> dict:
    return _get(f"{API}/thread/{thread_id}?alias={community}")


def thread_url(community: str, board: int, thread_id: str) -> str:
    return f"https://forum.nexon.com/{community}/board_view?board={board}&thread={thread_id}"
