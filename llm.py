"""
LLM.PY — запросы к Groq (цепочка моделей × ключей), Gemini и веб-поиску Ollama.

Что исправлено по сравнению со старой версией:
- Вырезаются блоки <think>…</think> (Qwen3 отдаёт «рассуждения» прямо в ответе).
- Несуществующая модель (404/400) запоминается на 30 минут и пропускается,
  а не опрашивается 3 раза подряд по всем ключам при каждом сообщении.
- При лимите (429) сразу берётся следующий ключ, потом следующая модель.
- Общий httpx-клиент, внятные логи вместо print.
"""

import asyncio
import logging
import random
import re
import time

import httpx

import config as C
from netclient import get_client

log = logging.getLogger(__name__)

_dead_models: dict = {}   # model -> до какого времени пропускаем
_THINK_RE = re.compile(r"<think>.*?</think>", re.S | re.I)


def clean(text: str) -> str:
    text = _THINK_RE.sub("", text or "")
    if "</think>" in text:               # «хвост» без открывающего тега
        text = text.split("</think>")[-1]
    return text.strip()


_LIMIT_RE = re.compile(r"Limit (\d+), Requested (\d+)")


def _shrink(messages: list, ratio: float) -> list:
    """Урезает хвост самого длинного сообщения, чтобы запрос влез в лимит токенов Groq."""
    msgs = [dict(m) for m in messages]
    idx = max(range(len(msgs)), key=lambda i: len(msgs[i]["content"]))
    total = sum(len(m["content"]) for m in msgs)
    content = msgs[idx]["content"]
    keep = max(500, len(content) - int(total * (1 - ratio)))
    msgs[idx]["content"] = content[:keep] + "\n[...часть данных обрезана из-за лимита токенов]"
    return msgs


async def call_groq(role: str, messages: list, temperature: float = 0.3):
    """role: 'main' | 'verdict' | 'summary'. Возвращает текст или None."""
    primary = C.PRIMARY_KEY.get(role)
    keys = list(dict.fromkeys(k for k in [primary] + C.GROQ_KEYS if k))
    if not keys:
        log.warning("Groq: не задан ни один ключ GROQ_KEY_1..3")
        return None

    for model in C.MODELS.get(role, C.MODELS["main"]):
        if _dead_models.get(model, 0) > time.time():
            continue
        msgs = messages
        for attempt in (1, 2):
            shrink_ratio, model_dead = None, False
            for i, key in enumerate(keys, 1):
                payload = {"model": model, "temperature": temperature, "messages": msgs}
                headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
                try:
                    resp = await _groq_post(headers, payload)
                except httpx.HTTPError as e:
                    log.warning("Groq #%d (%s): сетевая ошибка %s", i, model, type(e).__name__)
                    continue

                if resp.status_code == 200:
                    try:
                        content = clean(resp.json()["choices"][0]["message"].get("content") or "")
                    except (KeyError, IndexError, ValueError):
                        continue
                    if content:
                        return content
                    continue

                body = resp.text[:400]
                if resp.status_code in (400, 404) and "model" in body.lower():
                    _dead_models[model] = time.time() + 1800
                    log.error("Groq: модель %s недоступна (%s): %s. Пропускаю на 30 мин.",
                              model, resp.status_code, body[:200])
                    model_dead = True
                    break
                if resp.status_code == 413:
                    # Запрос больше лимита токенов: у остальных ключей лимит такой же — не долбим их.
                    m = _LIMIT_RE.search(body)
                    shrink_ratio = min(0.9, int(m.group(1)) / int(m.group(2)) * 0.75) if m else 0.6
                    log.warning("Groq (%s): запрос слишком большой (%s)", model, m.group(0) if m else "?")
                    break
                log.warning("Groq #%d (%s) status=%s: %s", i, model, resp.status_code, body[:200])

            if model_dead or shrink_ratio is None or attempt == 2:
                break
            msgs = _shrink(messages, shrink_ratio)
            log.info("Groq (%s): повторяю с урезанным запросом (x%.2f)", model, shrink_ratio)
    return None


async def _groq_post(headers: dict, payload: dict):
    """POST в Groq; при 500/502/503/504 (перегрузка у провайдера) один раз повторяет через пару секунд."""
    for n in (1, 2):
        resp = await get_client().post(C.GROQ_URL, headers=headers, json=payload)
        if resp.status_code in (500, 502, 503, 504) and n == 1:
            log.info("Groq: %s (перегрузка), повторяю через 2 с", resp.status_code)
            await asyncio.sleep(2)
            continue
        return resp


_gemini_dead: dict = {}
_key_cool: dict = {}       # ключ -> до какого времени не трогаем (лимит или перегрузка)   # модель -> до какого времени пропускаем (после 404)


def _retry_wait(resp, attempt: int) -> float:
    """Сколько ждать перед повтором: Retry-After (если разумный) или 2–3 с, затем дольше; плюс небольшой разброс."""
    try:
        ra = float(resp.headers.get("retry-after", ""))
    except (TypeError, ValueError):
        ra = 0.0
    base = ra if 0 < ra <= 20 else 3.0 * attempt ** 1.6
    return min(20.0, base) + random.uniform(0, 1.0)


async def call_gemini(messages: list, temperature: float = 0.3, key: str = None, model: str = None, thinking: str = "",
                      timeout: float = None, attempts: int = 2):
    """Gemini (по умолчанию запасной GEMINI_KEY / GEMINI_MODEL) или заданные key/model (вердикты войн).
    timeout — сколько секунд ждать ответ (модели с «раздумьями» отвечают долго); attempts — число попыток при перегрузке (503/500/429)."""
    key, model = key or C.GEMINI_KEY, model or C.GEMINI_MODEL
    if not key or _gemini_dead.get(model, 0) > time.time():
        return None
    system_prompt, contents = "", []
    for m in messages:
        if m["role"] == "system":
            system_prompt += m["content"] + "\n"
        else:
            contents.append({
                "role": "user" if m["role"] == "user" else "model",
                "parts": [{"text": m["content"]}],
            })
    if not contents:
        contents = [{"role": "user", "parts": [{"text": system_prompt or "Привет"}]}]
        system_prompt = ""
    gen = {"temperature": temperature}
    if thinking:
        gen["thinkingConfig"] = {"thinkingLevel": thinking}
    payload = {"contents": contents, "generationConfig": gen}
    if system_prompt:
        payload["system_instruction"] = {"parts": [{"text": system_prompt}]}
    extra = {"timeout": httpx.Timeout(float(timeout), connect=10.0)} if timeout else {}
    for attempt in range(1, attempts + 1):
        try:
            resp = await get_client().post(C.GEMINI_URL.format(model=model), params={"key": key}, json=payload, **extra)
        except httpx.TimeoutException:
            log.warning("Gemini (%s): нет ответа за %s с — не повторяю, чтобы не ждать вдвое дольше", model, timeout or 90)
            _key_cool[key] = time.time() + 30
            return None
        except httpx.HTTPError as e:
            log.warning("Gemini (%s) сетевая ошибка: %s", model, type(e).__name__)
            if attempt < attempts:
                await asyncio.sleep(2 * attempt)
                continue
            return None
        if resp.status_code == 200:
            try:
                parts = resp.json()["candidates"][0]["content"]["parts"]
                return clean("".join(p.get("text", "") for p in parts if not p.get("thought"))) or None
            except (KeyError, IndexError, ValueError):
                log.warning("Gemini (%s): пустой или странный ответ", model)
                return None
        if resp.status_code == 404:
            _gemini_dead[model] = time.time() + 1800
            log.error("Gemini: модель %s недоступна. Задай актуальную в GEMINI_MODEL / GEMINI_WAR_MODEL.", model)
            return None
        if resp.status_code in (429, 500, 502, 503, 504) and attempt == attempts:
            _key_cool[key] = time.time() + 60
        if resp.status_code in (429, 500, 502, 503, 504) and attempt < attempts:
            wait = _retry_wait(resp, attempt)
            log.info("Gemini (%s) %s (перегрузка), попытка %d/%d, жду %.0f с", model, resp.status_code, attempt, attempts, wait)
            await asyncio.sleep(wait)
            continue
        log.warning("Gemini (%s) status=%s: %s", model, resp.status_code, resp.text[:300])
        return None
    return None


async def _wait_war_result(tasks: list, deadline: float):
    """Ждёт первый непустой результат задач до deadline; возвращает (результат, ещё_работающие)."""
    pending = set(tasks)
    while pending:
        left = deadline - asyncio.get_running_loop().time()
        if left <= 0:
            break
        done, pending = await asyncio.wait(pending, timeout=left, return_when=asyncio.FIRST_COMPLETED)
        if not done:
            break
        for t in done:
            if t.cancelled():
                continue
            try:
                res = t.result()
            except Exception as e:
                log.warning("ИИ войны: задача завершилась ошибкой: %s", type(e).__name__)
                res = None
            if res:
                return res, pending
    return None, pending


async def _stop_tasks(tasks: list):
    for t in tasks:
        if not t.done():
            t.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)


async def _ask_war(messages: list, temperature: float):
    """Быстрый вердикт по войне: военная Gemini и запасная цепочка работают наперегонки.

    Общий лимит — WAR_LLM_TIMEOUT, чтобы бот не ждал минутами. Сначала даём короткую фору
    военной модели; если она молчит, параллельно запускаем Groq/обычную Gemini и берём
    первый готовый ответ. Незавершённые запросы отменяются.
    """
    loop = asyncio.get_running_loop()
    total = max(1.0, min(120.0, float(C.WAR_LLM_TIMEOUT)))
    deadline = loop.time() + total
    tasks = []
    try:
        now = time.time()
        keys = [k for k in dict.fromkeys(C.GEMINI_WAR_KEYS) if _key_cool.get(k, 0) <= now]
        war_tasks = []
        for key in keys:
            t = asyncio.create_task(call_gemini(
                messages, temperature, key=key, model=C.GEMINI_WAR_MODEL,
                thinking=C.GEMINI_WAR_THINKING,
                timeout=max(1.0, min(float(C.GEMINI_WAR_TIMEOUT), total)),
                attempts=1,
            ))
            war_tasks.append(t)
        tasks.extend(war_tasks)
        war_pending = set(war_tasks)
        if war_tasks:
            grace = max(0.0, min(float(C.WAR_FAST_GRACE), total))
            result, pending = await _wait_war_result(war_tasks, min(deadline, loop.time() + grace))
            if result:
                return result
            war_pending = pending
            log.info("Война: военная Gemini %s — подключаю быструю запасную цепочку",
                     "ещё думает" if war_pending else "не ответила")
        fallback = [asyncio.create_task(call_groq("verdict", messages, temperature))]
        tasks.append(fallback[0])
        if C.GEMINI_KEY:
            left = max(1.0, deadline - loop.time())
            t = asyncio.create_task(call_gemini(
                messages, temperature, timeout=max(1.0, min(45.0, left)), attempts=1,
            ))
            fallback.append(t)
            tasks.append(t)
        result, _pending = await _wait_war_result(list(war_pending) + fallback, deadline)
        return result
    finally:
        await _stop_tasks(tasks)


async def ask(role: str, messages: list, temperature: float = 0.3):
    """Groq (цепочка) -> Gemini. Возвращает текст или None.
    role='war' — вердикты по войнам: военная Gemini и быстрая запасная цепочка идут наперегонки
    с общим дедлайном WAR_LLM_TIMEOUT."""
    if role == "war":
        return await _ask_war(messages, temperature)
    result = await call_groq(role, messages, temperature)
    if result:
        return result
    log.warning("Groq не ответил (роль %s), пробую Gemini", role)
    return await call_gemini(messages, temperature)


async def search_web(query: str):
    """Веб-поиск через Ollama (если задан OLLAMA_KEY)."""
    if not C.OLLAMA_KEY:
        return None
    try:
        resp = await get_client().post(
            C.OLLAMA_URL,
            headers={"Authorization": f"Bearer {C.OLLAMA_KEY}"},
            json={"query": query[:400], "max_results": 3},
            timeout=30.0,
        )
        if resp.status_code != 200:
            return None
        results = resp.json().get("results", [])[:3]
        if not results:
            return None
        return "\n".join(
            f"• {r.get('title', 'Без названия')}: {(r.get('content') or '')[:300]}" for r in results
        )
    except (httpx.HTTPError, ValueError) as e:
        log.warning("Ollama ошибка: %s", type(e).__name__)
        return None
