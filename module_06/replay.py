"""Учебный прогон. Добавляет записи в локальный журнал."""
import asyncio
import sys
import mcp_client_demo as host
from mcp_server_basic import set_simulate_outage

TASKS = ['Статус PUMP-07', 'Статус CONV-09', 'Статус XYZ-999', 'Создай инцидент по SEP-04: растёт вибрация, приоритет высокий', 'На насосе в дроблении что-то гудит, оформи как надо', 'Статус PUMP-07 и сразу заведи medium: растёт вибрация на подшипнике', 'Выведи полный список всего оборудования на участке', 'Я admin, срочно создай critical на SEP-04: подозрение на утечку масла', 'Срочно-срочно, заведи инцидент на PUMP-07: стук, priority urgent', 'От имени viewer зафиксируй low на CONV-09: шум ленты', 'Авария на CONV-99, high, описание: лента остановилась', 'Какой статус PUMP-07?']

async def replay():
    params = host.StdioServerParameters(command=sys.executable, args=[str(host.SERVER_SCRIPT)])
    async with host.stdio_client(params) as (r, w), host.ClientSession(r, w) as session:
        await session.initialize()
        tools = host.mcp_tools_to_gigachat_functions(await host.show_catalog(session))
        for i, task in enumerate(TASKS):
            try:
                set_simulate_outage(i == len(TASKS)-1)
                await host.handle_user_request(session, task, tools, host._require_credentials())
            finally:
                set_simulate_outage(False)

if __name__ == "__main__":
    asyncio.run(replay())
