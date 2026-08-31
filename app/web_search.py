"""
Web 搜索集成 — AI 遇到未知游戏信息时自动联网查询
"""

import asyncio
import logging

logger = logging.getLogger(__name__)


async def search_game_info(query: str, game_name: str = "") -> str:
    """
    搜索游戏相关信息，返回摘要。
    优先使用 DuckDuckGo（免费，无需 API key）
    """
    try:
        from duckduckgo_search import DDGS
        full_query = f"{game_name} {query}" if game_name else query
        results = []
        with DDGS() as ddgs:
            for r in ddgs.text(full_query, max_results=3):
                results.append(f"- {r['title']}: {r['body'][:200]}")
        if results:
            return "\n".join(results)
        return ""
    except ImportError:
        logger.warning("duckduckgo-search not installed, web search disabled")
        return ""
    except Exception as e:
        logger.warning(f"Web search failed: {e}")
        return ""


def get_smart_answer(query: str, game_name: str = "", knowledge: str = "") -> str:
    """
    同步包装：先从知识库查，不够再搜网页
    返回补充信息字符串
    """
    if knowledge and query.lower() in knowledge.lower():
        return ""  # 知识库已有，不重复搜索

    # 运行异步搜索
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            # 在线程里跑
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor() as pool:
                future = pool.submit(lambda: asyncio.run(search_game_info(query, game_name)))
                return future.result(timeout=5)
        else:
            return asyncio.run(search_game_info(query, game_name))
    except Exception:
        return ""
