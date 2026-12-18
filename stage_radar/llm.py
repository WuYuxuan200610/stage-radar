"""LLM 总结与中文解释生成（SKILL.md §9）。"""
import json

PRESETS = {
    "kimi": "https://api.moonshot.cn/v1",
    "deepseek": "https://api.deepseek.com/v1",
    "boler": "",
}


class OpenAICompat:
    def __init__(self, base_url, api_key, model):
        self.base_url = base_url
        self.api_key = api_key
        self.model = model

    def chat(self, messages, temperature=0.2):
        import requests
        r = requests.post(
            f"{self.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={"model": self.model, "messages": messages, "temperature": temperature},
            timeout=60,
        )
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]


def summarize(client, title, abstract, profile):
    """让 LLM 用中文给出一篇文章的 TL;DR + 为什么与你相关 + 候选圈。

    只做语义解释，不宣称这是最终竞争审查；结论需结合全文与用户画像复核。
    """
    prompt = (
        "你是科研雷达的中文摘要助手。请只输出 JSON，不要多余文字。\n"
        f"标题：{title}\n摘要：{(abstract or '')[:1500]}\n"
        f"课题新颖性点（卖点子）：{profile.novelty_points}\n"
        f"技术工程化点（卖实现）：{profile.engineering_points}\n"
        '输出格式：{"tl_dr":"中文一句话做了什么","reason":"中文为什么可能与这个课题竞争","circle":"致命圈|降档圈|无关圈"}'
    )
    try:
        raw = client.chat([{"role": "user", "content": prompt}], temperature=0.2)
        data = json.loads(raw)
    except Exception:
        return {"tl_dr": "", "reason": "", "circle": "—"}
    return {
        "tl_dr": data.get("tl_dr", ""),
        "reason": data.get("reason", ""),
        "circle": data.get("circle", "—"),
    }
