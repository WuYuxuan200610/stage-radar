"""带重试的 HTTP GET（本轮内重试）。

为什么需要它：实测一次 Europe PMC 读超时会让整路来源记为 error，而旧实现
**没有任何轮内重试**——只能等第二天的定时任务补查，等于把"网络抖一下"
变成"用户晚一天拿到抢发信号"。抢发场景下一天的延迟是实质损失。

只重试**瞬时**失败（超时/连接重置/429/5xx）；4xx 这类确定性错误立刻返回，
不浪费用户时间，也不掩盖真实错误（错误仍会如实记入 coverage）。
"""
import threading
import time
from urllib.parse import urlparse

import requests

RETRY_STATUS = {429, 500, 502, 503, 504}
ATTEMPTS = 3
BACKOFF = 2.0          # 秒；第 n 次失败后等待 BACKOFF * 2^n

# ── 按主机限速 ────────────────────────────────────────────────
# 为什么需要：单次请求内的重试挡不住「一批查询」的自我限流。
# 实测 raft-applications 有 8 个检索词，连续 8 次打 arxiv，6 条来源全报 HTTP 429；
# 而单独探测 arxiv 连发 4 次全是 200 —— 差别只在速率。
# arxiv 官方要求同一客户端间隔不少于 3 秒。
HOST_MIN_INTERVAL = {
    "export.arxiv.org": 5.0,        # 官方「不少于 3 秒」，3s 实测仍偶发 429，留余量
    "api.openalex.org": 3.0,        # 实测 1.5 秒仍会在同一轮里连吃 4 个 429（见 data/logs）
    "api.crossref.org": 0.5,
    "www.ebi.ac.uk": 0.5,
    "eutils.ncbi.nlm.nih.gov": 0.5,
}
DEFAULT_MIN_INTERVAL = 0.0

_last_hit = {}
_throttle_lock = threading.Lock()


def _throttle(url):
    host = urlparse(url).netloc.lower()
    wait = HOST_MIN_INTERVAL.get(host, DEFAULT_MIN_INTERVAL)
    if wait <= 0:
        return
    with _throttle_lock:
        prev = _last_hit.get(host)
        now = time.monotonic()
        if prev is not None:
            gap = wait - (now - prev)
            if gap > 0:
                time.sleep(gap)
        _last_hit[host] = time.monotonic()


def get(url, *, params=None, headers=None, timeout=40, attempts=ATTEMPTS):
    """返回 Response；全部尝试失败则抛出最后一次的异常。"""
    last = None
    for i in range(attempts):
        _throttle(url)          # 同一主机的连续请求之间保持最小间隔
        try:
            r = requests.get(url, params=params, headers=headers, timeout=timeout)
            if r.status_code not in RETRY_STATUS:
                return r
            last = requests.HTTPError("HTTP %d" % r.status_code)
        except requests.RequestException as e:
            last = e
        if i < attempts - 1:
            time.sleep(BACKOFF * (2 ** i))
    raise last
