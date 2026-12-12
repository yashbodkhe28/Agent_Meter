"""Chat: one question, two real answers.

- "baseline" is a normal chatbot call: the strong model, the whole conversation, every time.
- "agentmeter" puts AgentMeter in front of it. By default it uses the same strong model, so the two
  answers are a like-for-like comparison and only steps 2 and 4 apply. With model="auto":
    1. route   - short, plain questions start on the cheap model; code, maths, long or
                 repeated questions go straight to the strong one;
    2. trim    - recent messages are sent whole, older ones are shortened;
    3. check   - a cheap second call reads a cheap-model answer; if it misses the question,
                 the strong model answers again;
    4. meter   - every call, including the check, is counted in the cost shown.

Both sides get the same system prompt, reasoning effort and answer limit, and run at the same
time. This is not the benchmarked coding agent: there are no tests to run on a chat answer, so
the check is a model's opinion, not proof.

Questions and answers are never written to disk. Only the cost of each call is.
"""
import queue
import threading
import time

from agentmeter.embed import cosine, get_embedder
from web import runner

STRONG = runner.REAL_MODEL
CHEAP = runner.CHEAP_MODEL
MAX_OUT = 2000            # tokens per answer, including hidden reasoning
MAX_HISTORY_CHARS = 12000  # older exchanges beyond this are dropped for both sides
KEEP_WHOLE = 2            # exchanges AgentMeter sends in full
SHORTEN_TO = 300          # characters kept from each older message
REPEAT_SIM = 0.85
WORST_USD = 0.06          # more than one question can cost, both sides together

SYSTEM = ("You are a helpful assistant in a chat window. Answer the question directly and clearly. "
          "Use Markdown when it helps: short paragraphs, lists, tables, and fenced code blocks with a "
          "language name. Write maths in plain text, not LaTeX.")
JUDGE = ("You check a chatbot's answer. The question may be a follow-up: use the earlier chat to see what it "
         "refers to. Reply with exactly OK if it answers the question and has no "
         "clear mistake. Otherwise reply REDO: and the reason in at most 12 words.")

CODE_HINTS = ("```", "code", "function", "python", "javascript", "java ", "c++", "sql", "regex", "bug",
              "algorithm", "program", "script", "html", "css", "compile", "traceback", "exception")
HARD_HINTS = ("prove", "derive", "calculate", "solve", "equation", "integral", "probability", "step by step",
              "how many", "puzzle", "riddle", "design a", "architecture", "analyse", "analyze", "trade-off")


def pick_route(message, history):
    """Returns (model, plain reason, repeated)."""
    emb = get_embedder()
    v = emb.embed(message)
    if any(cosine(v, emb.embed(h["q"])) >= REPEAT_SIM for h in history):
        return STRONG, "You asked this before, so it goes to the stronger model with a nudge to try another way", True
    low = message.lower()
    if any(h in low for h in CODE_HINTS):
        return STRONG, "Looks like a coding question, so it goes to the stronger model", False
    if any(h in low for h in HARD_HINTS):
        return STRONG, "Looks like it needs careful reasoning, so it goes to the stronger model", False
    if len(message) > 500:
        return STRONG, "Long question, so it goes to the stronger model", False
    return CHEAP, "Short, plain question, so it starts on the cheaper model", False


def clip_history(history):
    """Newest exchanges that fit the limit. The same cut applies to both sides."""
    kept, size = [], 0
    for h in reversed(history):
        size += len(h["q"]) + max(len(h.get("agentmeter") or ""), len(h.get("baseline") or ""))
        if size > MAX_HISTORY_CHARS:
            break
        kept.append(h)
    return kept[::-1]


def build_messages(side, message, history, trim=False, repeated=False):
    """Returns (messages, how many older messages were shortened)."""
    system, short = SYSTEM, 0
    if repeated:
        system += (" The user is asking something they already asked, so the earlier answer did not help. "
                   "Take a different approach instead of repeating it.")
    msgs = [{"role": "system", "content": system}]
    turns = [h for h in history if h.get(side)]
    for i, h in enumerate(turns):
        old = trim and i < len(turns) - KEEP_WHOLE
        for role, text in (("user", h["q"]), ("assistant", h[side])):
            if old and len(text) > SHORTEN_TO:
                text, short = text[:SHORTEN_TO] + " [shortened]", short + 1
            msgs.append({"role": role, "content": text})
    msgs.append({"role": "user", "content": message})
    return msgs, short


def call(model, messages, on_text=None, max_tokens=MAX_OUT, effort="low", gone=None):
    """One streamed model call. The key comes from runner's thread-local (see runner._patch_litellm)."""
    import litellm
    litellm.suppress_debug_info = True
    litellm.drop_params = True
    t0 = time.perf_counter()
    chunks, text, first = [], "", None
    stream = litellm.completion(model=model, messages=messages, max_tokens=max_tokens, reasoning_effort=effort,
                                stream=True, stream_options={"include_usage": True}, num_retries=2, timeout=90)
    for c in stream:
        if gone is not None and gone.is_set():
            # Stop paying for an answer nobody is reading. OpenAI sends the real usage only at the end,
            # so count it from the text, plus an allowance for hidden reasoning.
            close = getattr(getattr(stream, "completion_stream", None), "close", None)
            if close:
                close()
            tin = litellm.token_counter(model=model, messages=messages)
            tout = min(max_tokens, litellm.token_counter(model=model, text=text) + 300)
            return {"text": text, "model": model, "in": tin, "out": tout, "first_ms": 0, "finish": "stopped",
                    "cost": sum(litellm.cost_per_token(model=model, prompt_tokens=tin, completion_tokens=tout))}
        chunks.append(c)
        piece = (c.choices[0].delta.content or "") if c.choices else ""
        if piece:
            first = first or time.perf_counter() - t0
            text += piece
            if on_text:
                on_text(piece)
    full = litellm.stream_chunk_builder(chunks, messages=messages)
    return {"text": text, "model": model, "in": full.usage.prompt_tokens, "out": full.usage.completion_tokens,
            "cost": float(litellm.completion_cost(completion_response=full, model=model)),
            "first_ms": int((first or 0) * 1000), "finish": full.choices[0].finish_reason}


def plain_error(e, api_key):
    name = type(e).__name__
    if "Authentication" in name:
        return "OpenAI did not accept that key. Check that you copied all of it."
    if "RateLimit" in name:
        return "OpenAI says this key is out of credit or is being rate limited."
    if "NotFound" in name or "PermissionDenied" in name:
        return "This OpenAI key cannot use the model needed here."
    if "Timeout" in name or "Connection" in name:
        return "Could not reach OpenAI. Try again."
    return "The model call failed: " + runner.redact(str(e), api_key)[:160]


def answer(message, history, compare=True, api_key=None, model_choice="same"):
    """Yields event dicts until both sides are done. The caller has already reserved WORST_USD."""
    history = clip_history(history)
    q = queue.Queue()
    gone = threading.Event()  # the visitor left or pressed Stop: end the call, start no new one
    sides = ["agentmeter", "baseline"] if compare else ["agentmeter"]
    left = [len(sides)]
    lock = threading.Lock()

    def run(side):
        runner._key.v = api_key
        t0, calls, first = time.perf_counter(), [], None
        emit = lambda type_, **kw: q.put({"side": side, "type": type_, **kw})  # noqa: E731

        def ask(*a, **kw):
            r = call(*a, gone=gone, **kw)
            calls.append(r)
            runner.record_chat_cost(side, r["model"], r["cost"], byok=bool(api_key))
            return r

        try:
            delta = lambda p: emit("delta", text=p)  # noqa: E731
            if side == "baseline":
                msgs, _ = build_messages(side, message, history)
                emit("start", model=STRONG)
                r = ask(STRONG, msgs, delta)
            else:
                model, why, repeated = pick_route(message, history)
                if model_choice == "same":
                    model = STRONG
                    why = "You asked this before, so it gets a nudge to try another way" if repeated else None
                msgs, short = build_messages(side, message, history, trim=True, repeated=repeated)
                emit("start", model=model)
                if why:
                    emit("note", text=why, tone="amber" if repeated else "mint")
                if short:
                    emit("note", text=f"Shortened {short} older message{'s' if short > 1 else ''} to send less text",
                         tone="mint")
                r = ask(model, msgs, delta)
                first = r["first_ms"]
                if model == CHEAP and not gone.is_set():
                    emit("checking")
                    last = [h for h in history if h.get(side)][-1:]
                    before = "".join(f"Earlier chat:\nUser: {h['q'][-800:]}\nChatbot: {h[side][:1500]}\n\n" for h in last)
                    try:
                        verdict = ask(CHEAP, [{"role": "system", "content": JUDGE},
                                              {"role": "user", "content": f"{before}Question:\n{message[:4000]}\n\n"
                                                                          f"Answer:\n{r['text'][:8000]}"}],
                                      max_tokens=600)["text"].strip()
                    except Exception:
                        verdict = ""
                    if verdict.upper().startswith("REDO") or not r["text"].strip():
                        reason = verdict.partition(":")[2].strip()[:120]
                        emit("note", tone="amber", text="A second look was not happy with the cheap answer"
                             + (f" ({reason})" if reason else "") + ", so the stronger model answered again")
                        emit("restart", model=STRONG)
                        r = ask(STRONG, msgs, delta)
                    elif verdict.upper().startswith("OK"):
                        emit("note", tone="mint", text="A second look found no problem with the answer")
                    else:
                        emit("note", tone="amber", text="The second look did not work this time, so this answer is unchecked")
            if r["finish"] == "length":
                emit("note", tone="amber", text="The answer hit the length limit and may be cut off")
            emit("done", text=r["text"], model=r["model"], cost=sum(c["cost"] for c in calls),
                 ms=int((time.perf_counter() - t0) * 1000), first_ms=first or r["first_ms"],
                 tokens_in=sum(c["in"] for c in calls), tokens_out=sum(c["out"] for c in calls),
                 calls=[{"model": c["model"], "cost": c["cost"]} for c in calls])
        except Exception as e:
            emit("error", message=plain_error(e, api_key), cost=sum(c["cost"] for c in calls))
        finally:
            runner._key.v = None
            with lock:
                left[0] -= 1
                if left[0] == 0:  # released here, not in the generator, so leaving early cannot free it too soon
                    runner.release_chat(WORST_USD, byok=bool(api_key))
                    q.put(None)

    for s in sides:
        threading.Thread(target=run, args=(s,), daemon=True).start()

    def events():
        try:
            while (ev := q.get()) is not None:
                yield ev
            yield {"type": "end"}
        finally:
            gone.set()

    return events()
