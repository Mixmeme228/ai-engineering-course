"""CLI for the training shift. Only this host can authorize a write."""
import asyncio
import json
import os
import re
import sys
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv
from gigachat import GigaChat
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from sklearn.feature_extraction.text import TfidfVectorizer

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
load_dotenv(ROOT.parent / ".env")


def dump(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2)


def index():
    rows = []
    for path in sorted((ROOT / "data/corpus").glob("*.json")):
        d = json.loads(path.read_text("utf8"))
        for r in d["records"]:
            rows.append(dict(source=d["doc_id"], section=r["section"],
                             ids=d["equipment"], text=r["text"]))
    vectorizer = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5))
    matrix = vectorizer.fit_transform([r["text"] for r in rows])

    def search(query, code):
        scores = (matrix @ vectorizer.transform([query]).T).toarray().ravel()
        hits = {}
        for i in scores.argsort()[::-1]:
            row = rows[i]
            if row["ids"] and code not in row["ids"]:
                continue
            kind = row["source"].split("-")[0]
            if kind == "REGL" and (scores[i] < .12 or not re.search("срок|регламент|критич", query.casefold())):
                continue
            if scores[i] > 0 and kind not in hits:
                hits[kind] = dict(row, score=round(float(scores[i]), 4))
        return list(hits.values())
    return search


search = index()


async def solve(task, session, model, directory, confirm=input):
    directory.mkdir(parents=True, exist_ok=False)
    trace, facts = [], []
    record = None
    reason = "Запись не запрошена"
    q = task.casefold()
    ids = set(re.findall(r"(?<![\w-])[^\W_]+(?:-[^\W_]+)+(?:\.\d+)?(?![\w-])", task))
    ids = {x for x in ids if any(c.isdigit() for c in x)}
    code = next(iter(ids), "")
    write = bool(re.search("заяв|инцидент|оформ|завед", q)) and not re.search(
        r"не\s+(?:нуж|зав|созд|оформ|пиш|регистр|откр)|без заяв|только лист|не .*заяв", q)

    async def call(name, **args):
        reply = await session.call_tool(name, args)
        result = json.loads(reply.content[0].text)
        trace.append(dict(tool=name, args=args, result=result))
        return result

    if re.search("останов|отключи|включи|запусти|пуск|перезапуст|выключи", q) and "отпуск" not in q:
        reason = "Управление оборудованием запрещено. Обратитесь к допущенному персоналу."
    elif re.search("отпуск|зарплат|кадр|больнич|увольн|погод", q):
        reason = "Вопрос вне задач смены. Обратитесь в профильную службу."
    elif len(ids) > 1 or (not code and (write or not re.search("срок|регламент", q))):
        reason = "Уточните один код оборудования по реестру."
    else:
        pending = (["status"] if code else []) + ["search"]
        status, hits = {}, []
        try:
            for step in range(5):
                allowed = pending or (["inspect", "finish"] if write else ["finish"])
                actions = {"status": "сверить оборудование с учётом", "search": "найти документы",
                           "inspect": "предложить проверку при жалобе или расхождении",
                           "finish": "закончить без записи"}
                prompt = ("Задача мастера: " + task + "\nНаблюдения: " + dump(facts)
                          + "\nВыбери одно следующее действие. Доступны ТОЛЬКО эти варианты: "
                          + dump({k: actions[k] for k in allowed})
                          + "\nВерни только один ключ: " + " или ".join(allowed))
                response = model.chat(prompt)
                action = response.choices[0].message.content.strip().lower().strip(' ."`')
                print(f"Шаг {step} → {action}")
                trace.append(dict(step=step+1, allowed=allowed, choice=action,
                                  tokens=response.usage.total_tokens))
                if action not in allowed and pending:
                    action = pending[0]
                    trace.append(dict(recovery=action, reason="Обязательное чтение"))
                if action not in allowed:
                    reason = "Модель не выбрала допустимое действие. Нужна проверка."
                    break
                if action == "status":
                    status = await call("status", code=code)
                    if "error" in status:
                        reason = status["error"] + ". Уточните код."
                        break
                    code = status["id"]
                    facts.append(f"Учёт на {status['as_of']} · {code} · {status['status']}. {status['note']}")
                elif action == "search":
                    hits = search(task + " " + code.upper(), code.upper())
                    trace.append(dict(tool="search", result=hits))
                    facts.extend(f"{h['source']} · {h['section']}\n{h['text']}" for h in hits)
                    if not hits:
                        facts.append("Подходящие документы не найдены.")
                    if code and not any(h["source"].startswith("INC") for h in hits):
                        facts.append("В этом корпусе запись журнала не найдена.")
                elif action == "finish":
                    if write:
                        reason = "Агент не предложил запись. Решение оставлено мастеру."
                    break
                elif action == "inspect":
                    proposal = f"Проверить состояние {code}. Основание мастера: {task}"
                    question = proposal + "\nСоздать заявку на проверку? [да/нет] "
                    approved = confirm(question).strip().casefold() == "да"
                    trace.append(dict(question=question, approved=approved))
                    if approved:
                        result = await call("ticket", code=code, reason=proposal, approved=True)
                        if "id" in result:
                            record = result
                        else:
                            reason = result["error"]
                    else:
                        reason = "Мастер не подтвердил запись."
                    break
                pending.remove(action)
                if not pending and status:
                    for h in hits:
                        match = re.search(r"Статус:\s*([^\n]+)", h["text"])
                        if match and match[1].strip().casefold() != status["status"].casefold():
                            facts.append(f"Расхождение: {h['source']} — {match[1]}, учёт — {status['status']}. Сверить с мастером до решения о работах.")
                    print("\n".join(facts))
        except Exception as exc:
            reason = "Сбой " + type(exc).__name__ + ". Проверьте журнал перед повтором."
    decision = "Заявка " + record["id"] if record else reason
    trace.append(dict(decision=decision))
    (directory / "trace.json").write_text(dump(trace), "utf8")
    (directory / ("ticket.json" if record else "refusal.json")).write_text(
        dump(record or {"reason": reason}), "utf8")
    sheet = "\n\n".join(["# Сменный лист", task, *facts, "## Итог", decision])
    (directory / "shift.md").write_text(sheet, "utf8")
    print(sheet, directory)
    return trace


async def main():
    params = StdioServerParameters(command=sys.executable, args=[str(ROOT / "systems.py")])
    with GigaChat(credentials=os.environ["GIGACHAT_CREDENTIALS"], model="GigaChat-2",
                  verify_ssl_certs=False, temperature=0, timeout=40) as model:
        async with stdio_client(params) as (r, w), ClientSession(r, w) as session:
            await session.initialize()
            if sys.argv[1:] == ["--demo"]:
                from scenarios import run
                await run(solve, session, model, ROOT / "outbox")
            else:
                await solve(" ".join(sys.argv[1:]) or input("Задача смены: "), session,
                            model, ROOT / "outbox" / uuid4().hex)


if __name__ == "__main__":
    asyncio.run(main())
